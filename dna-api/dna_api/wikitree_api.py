"""The WikiTree API (https://github.com/wikitree/wikitree-api): asking for profiles, and turning
them into rows for wikitree.save_profiles (../db/changes/0012_wikitree_fetch.sql).

Only public data is asked for, without signing in. WikiTree's app policies
(https://www.wikitree.com/wiki/Help:App_Policies) want an appId on every request, and allow each
user 200 requests a minute and 4,000 an hour. This stays far below that: one request at a time,
never closer together than `pause` seconds, and up to BATCH people in each.
"""
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

APP_ID = "cognate"
BATCH = 100

# What the WikiTree data here has always held. Biographies are left on WikiTree on purpose.
FIELDS = ("Id", "Name", "Prefix", "FirstName", "MiddleName", "RealName", "Nicknames",
          "LastNameAtBirth", "LastNameCurrent", "LastNameOther", "Suffix", "Gender", "BirthDate",
          "DeathDate", "BirthLocation", "DeathLocation", "Father", "Mother", "IsLiving", "Privacy",
          "NoChildren", "NoSiblings", "Touched", "IsRedirect", "Spouses", "Categories")

# WikiTree field -> column of wikitree.person, for the ones that are plain text
TEXT = {"Prefix": "prefix", "RealName": "preferred_name", "Nicknames": "nicknames",
        "LastNameAtBirth": "last_name_birth", "LastNameCurrent": "last_name_current",
        "LastNameOther": "last_name_other", "Suffix": "suffix", "BirthLocation": "birth_place",
        "DeathLocation": "death_place"}


class WikiTreeUnavailable(Exception):
    """WikiTree could not be reached, or is refusing for now: worth trying again later."""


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
    for f, column in (("IsLiving", "is_living"), ("NoChildren", "no_children"), ("NoSiblings", "no_siblings")):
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


class WikiTreeApi:
    def __init__(self, url: str, pause: float = 2.0, opener=urllib.request.urlopen):
        self.url, self.pause, self.open = url, pause, opener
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
            raise WikiTreeUnavailable("WikiTree asked for fewer requests for now." if e.code == 429
                                      else f"WikiTree answered with an error ({e.code}).") from e
        except ValueError as e:
            raise WikiTreeUnavailable("WikiTree sent something that isn't data; it may be down for maintenance.") from e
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
        got = self._get(action="getAncestors", key=key, depth=depth, resolveRedirect=1)
        rows = [r for r in map(profile_row, _items(got.get("ancestors"))) if r]
        if not rows:
            raise NotOnWikiTree(f"WikiTree has no public profile {key}.")
        parents = {r.get(c) for r in rows for c in ("father_id", "mother_id")}
        who = (next((r for r in rows if r["wikitree_id"].casefold() == slug(key).casefold() or str(r["id"]) == key), None)
               or next((r for r in rows if r["id"] == _int(got.get("user_id"))), None)
               or next((r for r in rows if r["id"] not in parents), rows[0]))
        return who, rows

    def people(self, ids: list[int]) -> tuple[list[dict], dict[int, int]]:
        """(rows, {old id: new id} for profiles merged into another one) for up to BATCH people.
        Anyone WikiTree no longer shows is left out of both."""
        got = self._get(action="getPeople", keys=",".join(map(str, ids)), resolveRedirect=1)
        if got.get("status"):
            raise WikiTreeUnavailable(f"WikiTree answered: {str(got['status'])[:200]}")
        rows = {r["id"]: r for r in map(profile_row, (p for p in _items(got.get("people"))
                                                    if not _flag(p.get("IsRedirect")))) if r}
        by_key = got.get("resultByKey") or got.get("resultsByKey") or {}
        by_key = by_key if isinstance(by_key, dict) else {}
        moved = {}
        for i in ids:
            now = _int((by_key.get(str(i)) or {}).get("Id"))
            if now and now != i and now in rows and i not in rows:
                moved[i] = now
        return list(rows.values()), moved
