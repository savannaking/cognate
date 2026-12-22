"""The WikiTree API (https://github.com/wikitree/wikitree-api): asking for profiles, and turning
them into rows for wikitree.save_profiles (../db/changes/0012_wikitree_fetch.sql).

Only public data is asked for, without signing in. WikiTree's app policies
(https://www.wikitree.com/wiki/Help:App_Policies) want an appId on every request, and allow each
user 200 requests a minute and 4,000 an hour. This stays far below that: one request at a time,
never closer together than `pause` seconds, and up to BATCH people in each.
"""
import json
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

import certifi

APP_ID = "cognate"
BATCH = 100

# What the WikiTree data here has always held (but for "no more siblings", which the API doesn't
# give). Biographies are left on WikiTree on purpose.
FIELDS = ("Id", "Name", "Prefix", "FirstName", "MiddleName", "RealName", "Nicknames",
          "LastNameAtBirth", "LastNameCurrent", "LastNameOther", "Suffix", "Gender", "BirthDate",
          "DeathDate", "BirthLocation", "DeathLocation", "Father", "Mother", "IsLiving", "Privacy",
          "NoChildren", "Touched", "IsRedirect", "Spouses", "Categories")

# WikiTree field -> column of wikitree.person, for the ones that are plain text
TEXT = {"Prefix": "prefix", "RealName": "preferred_name", "Nicknames": "nicknames",
        "LastNameAtBirth": "last_name_birth", "LastNameCurrent": "last_name_current",
        "LastNameOther": "last_name_other", "Suffix": "suffix", "BirthLocation": "birth_place",
        "DeathLocation": "death_place"}


class WikiTreeUnavailable(Exception):
    """WikiTree could not be reached, or is refusing for now: worth trying again later."""


class WikiTreeBroken(WikiTreeUnavailable):
    """WikiTree itself failed on this request; another kind of request may still work."""


class NotOnWikiTree(Exception):
    """WikiTree answered, and has nothing it will show for this ID: trying again won't help."""


def _text(v) -> str | None:
    return str(v).replace("\x00", "").strip() or None if v is not None else None


def _date(v) -> str | None:
    """1822-12-00 -> 18221200, as in WikiTree's data dumps, which wt_date_parse reads."""
    digits = str(v or "").replace("-", "")
    return digits if re.fullmatch(r"[0-9]{8}", digits) and digits != "00000000" else None


def _int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _flag(v) -> bool:
    return str(v).lower() in ("1", "true")


def slug(name) -> str:
    """A WikiTree ID or category title as WikiTree's URLs write it (De Lazy-2 -> De_Lazy-2)."""
    return re.sub(r"^Category:", "", str(name).strip()).replace(" ", "_")


def _items(v) -> list:
    """A list, whichever way WikiTree sent it: an array, or an object keyed by ID."""
    return list(v.values()) if isinstance(v, dict) else list(v or [])


def profile_row(p: dict) -> dict | None:
    """One API profile as a row for save_profiles, or None if it doesn't say who it is.
    Something WikiTree left out (it does for private profiles) is left out here too, so that
    what is already stored is not blanked."""
    pid = _int(p.get("Id"))
    if not pid or pid < 0 or not re.fullmatch(r".+-[0-9]+", str(p.get("Name") or "")):
        return None
    row = {"id": pid, "wikitree_id": slug(p["Name"])}
    row |= {column: _text(p[f]) for f, column in TEXT.items() if f in p}
    if "FirstName" in p or "MiddleName" in p:
        row["given_names"] = " ".join(x for x in (_text(p.get("FirstName")), _text(p.get("MiddleName"))) if x) or None
    if "Gender" in p:
        row["gender"] = {"Male": "M", "Female": "F"}.get(p["Gender"])
    for f, column in (("BirthDate", "birth_date"), ("DeathDate", "death_date")):
        if f in p:
            row[column] = _date(p[f])
    for f, column in (("Father", "father_id"), ("Mother", "mother_id")):
        parent = _int(p.get(f))                 # 0: none recorded; null: WikiTree isn't saying
        if parent is not None and parent >= 0:
            row[column] = parent or None
    for f, column in (("IsLiving", "is_living"), ("NoChildren", "no_children")):
        if p.get(f) is not None:
            row[column] = _flag(p[f])
    if _int(p.get("Privacy")) is not None:
        row["privacy"] = _int(p["Privacy"])
    if "Touched" in p:
        row["touched"] = _text(p["Touched"])
    if p.get("Spouses") is not None:
        row["spouses"] = [s for s in map(_marriage, _items(p["Spouses"])) if s]
    if p.get("Categories") is not None:
        row["categories"] = sorted({slug(c) for c in _items(p["Categories"]) if _text(c)})
    return row


def _marriage(s: dict) -> dict | None:
    """A marriage from an entry of `Spouses`. The older API actions name its fields
    marriage_date, marriage_location and data_status; getPeople MarriageDate, MarriageLocation
    and DataStatus."""
    sid = _int(s.get("Id"))
    if not sid or sid < 0:
        return None
    status = s.get("data_status") or s.get("DataStatus")
    status = status if isinstance(status, dict) else {}
    return {"id": sid, "date": _date(s.get("marriage_date") or s.get("MarriageDate")),
            "place": _text(s.get("marriage_location") or s.get("MarriageLocation")),
            "date_status": _text(status.get("marriage_date") or status.get("MarriageDate")),
            "place_status": _text(status.get("marriage_location") or status.get("MarriageLocation"))}


def _opener():
    # Windows only lists the root certificates it has needed so far, and Python can't fetch the
    # rest, so certifi's are added to the computer's own.
    context = ssl.create_default_context()
    context.load_verify_locations(certifi.where())
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=context)).open


class WikiTreeApi:
    def __init__(self, url: str, pause: float = 2.0, opener=None):
        self.url, self.pause, self.open = url, pause, opener or _opener()
        self._last = 0.0

    def _get(self, **params) -> dict:
        wait = self._last + self.pause - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        query = urllib.parse.urlencode(params | {"fields": ",".join(FIELDS), "appId": APP_ID})
        req = urllib.request.Request(f"{self.url}?{query}", headers={"User-Agent": APP_ID, "Accept": "application/json"})
        try:
            with self.open(req, timeout=60) as res:
                data = json.loads(res.read())
        except urllib.error.HTTPError as e:
            if e.code >= 500:
                raise WikiTreeBroken(f"WikiTree answered with an error ({e.code}).") from e
            raise WikiTreeUnavailable("WikiTree asked for fewer requests for now." if e.code == 429
                                      else f"WikiTree refused the request ({e.code}).") from e
        except ValueError as e:                 # its error page, which comes with status 200
            raise WikiTreeBroken("WikiTree answered with an error page.") from e
        except OSError as e:                    # no connection, a timeout, a certificate problem
            raise WikiTreeUnavailable(f"Could not reach WikiTree ({getattr(e, 'reason', e)}).") from e
        finally:
            self._last = time.monotonic()
        first = data[0] if isinstance(data, list) and data else data
        if not isinstance(first, dict):
            raise WikiTreeUnavailable("WikiTree sent an empty answer.")
        if "limit" in str(first.get("status") or "").lower():
            raise WikiTreeUnavailable("WikiTree asked for fewer requests for now.")
        return first

    def ancestors(self, key: str, depth: int) -> tuple[dict, list[dict]]:
        """(the person asked for, everyone returned: them and their ancestors), as rows. The
        person's own ID can differ from `key` when the profile was merged into another."""
        try:
            got = self._get(action="getAncestors", key=key, depth=depth, resolveRedirect=1)
        except WikiTreeBroken:
            # getAncestors failed for every profile when this was written (December 2026), while
            # getPeople gave the same people.
            rows, target = self._people(key, ancestors=depth)
            who = next((r for r in rows if r["id"] == target.get(key)), None)
        else:
            rows = [r for r in map(profile_row, _items(got.get("ancestors"))) if r]
            parents = {r.get(c) for r in rows for c in ("father_id", "mother_id")}
            who = (next((r for r in rows if r["wikitree_id"].casefold() == slug(key).casefold() or str(r["id"]) == key), None)
                   or next((r for r in rows if r["id"] == _int(got.get("user_id"))), None)
                   or next((r for r in rows if r["id"] not in parents), None))
        if who is None:
            raise NotOnWikiTree(f"WikiTree has no public profile {key}.")
        return who, rows

    def people(self, ids: list[int]) -> tuple[list[dict], dict[int, int]]:
        """(rows, {old id: new id} for profiles merged into another one) for up to BATCH people.
        Anyone WikiTree no longer shows is left out of both."""
        rows, target = self._people(",".join(map(str, ids)))
        here = {r["id"] for r in rows}
        return rows, {int(k): now for k, now in target.items() if now != int(k) and now in here}

    def _people(self, keys: str, **params) -> tuple[list[dict], dict[str, int]]:
        """getPeople: (rows, {key: the id of the profile it stands for now})."""
        got = self._get(action="getPeople", keys=keys, **params)
        if got.get("status"):
            raise WikiTreeUnavailable(f"WikiTree answered: {str(got['status'])[:200]}")
        rows = [r for r in map(profile_row, _items(got.get("people"))) if r]
        target = {}
        by_key = got.get("resultByKey")
        for key, entry in (by_key.items() if isinstance(by_key, dict) else ()):
            # a merged profile keeps its old Id here: {"Id": 12, "status": "Redirected to 34/Sample-5"}
            m = re.match(r"Redirected to ([0-9]+)/", str(entry.get("status") or ""))
            now = int(m[1]) if m else _int(entry.get("Id"))
            if now:
                target[key] = now
        return rows, target
