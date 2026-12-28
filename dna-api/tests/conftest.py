import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dna_api.app import create_app
from dna_api.config import Settings
from dna_api.tree import KIT_FIELDS, PRIVATE_FIELDS, SITE_FIELDS, Person, TreeUnavailable

FIX = Path(__file__).parent / "fixtures"

# The fake tree database. As in the real WikiTree data, the testers are mostly missing (they are
# living); Indb-4 is the exception. Parent-2 has no parents in the WikiTree data (an override can add one).
# The testers are private people (PRIVATE), with their parents recorded there: Tester-2
# through a private in-between father, Tester-3 as the son of Tester-1. Gedmatch-0001 is a
# private person for a kit nobody is known for yet (no parents), Unknown-0001.
DB = {p.wikitree_id: p for p in [
    Person("Ancestor-1", "", "", "Adam", "Ancestor"),
    Person("Parent-1", "Ancestor-1", "", "Paul", "Parent"),
    Person("Parent-2", "", "", "Pam", "Parent"),
    Person("Indb-4", "Parent-1", "", "Ivy Mae", "Indb"),
    Person("Stranger-9", "", "", "Sam", "Stranger"),
]}
WIKITREE_SEX = {"Ancestor-1": "M", "Parent-1": "M", "Parent-2": "F", "Indb-4": "F"}


def _private(wikitree_id, sex, father=None, mother=None, given=None, surname=None):
    return {"wikitree_id": wikitree_id, "given_names": given, "last_name_birth": surname,
            "suffix": None, "gender": sex, "birth_year": None, "is_living": True,
            "father": father, "mother": mother, "notes": None}


PRIVATE = [
    _private("Tester-1", "F", "Parent-1", "Parent-2", "Tess", "Tester"),
    _private("Two-0001", "M", "Ancestor-1"),
    _private("Tester-2", "M", "Two-0001", None, "Bobby", "Two"),
    _private("Tester-3", "M", "Tester-1"),
    _private("Unknown-0001", "M", None, None, "Gus", "Gedmatch"),
]


class FakeTree:
    """Stands in for the database. Its dna.kits rows are fixtures/kits.json, numbered from 1
    (kit_id), each with the wikitree_id of the person it belongs to; kits() adds the person's
    name and sex, as KITS_SQL reads them through the link."""
    down = False

    def __init__(self):
        self.rows = [dict(r, kit_id=i) for i, r in enumerate(
            json.loads((FIX / "kits.json").read_text(encoding="utf-8")), 1)]
        # dna.person_tags: the fixture's tags are on each kit's person
        self.ptags: dict[str, list[str]] = {}
        for r in self.rows:
            for t in r.pop("tags", []) or []:
                if t.casefold() not in {x.casefold() for x in self.ptags.get(r["wikitree_id"], [])}:
                    self.ptags.setdefault(r["wikitree_id"], []).append(t)
        self.private = {r["wikitree_id"]: dict(r) for r in PRIVATE}
        self.matches = {}        # (kit1, kit2) -> {total_cm, segs}
        self.overrides = {}      # tree_parent_overrides: wikitree_id -> row
        self.notes = {}          # person_notes: wikitree_id -> notes
        self.unused_tags = []    # labels in dna.tags that no kit carries
        self.reconstructed = []  # dna.reconstruction_segments rows, with the ancestor's ID
        self.sides = []          # dna.segment_sides rows
        self.side_clashes = []   # dna.side_conflicts rows

    def _check(self):
        if self.down:
            raise TreeUnavailable("container not running")

    def _all(self):
        """WikiTree plus the private people, private first (as tree_person reads them)."""
        out = {w: p for w, p in DB.items()}
        for w, o in self.overrides.items():          # applied over WikiTree's parents
            if w in out:
                out[w] = out[w]._replace(father=o["father"] or out[w].father,
                                         mother=o["mother"] or out[w].mother)
        for r in self.private.values():
            out[r["wikitree_id"]] = Person(r["wikitree_id"], r["father"] or "", r["mother"] or "",
                                           r["given_names"] or "", r["last_name_birth"] or "")
        return out

    def ancestry(self, ids):
        self._check()
        everyone, seen, todo = self._all(), {}, [i for i in ids]
        while todo:
            w = todo.pop()
            if w in everyone and w not in seen:
                seen[w] = everyone[w]
                todo += [x for x in (seen[w].father, seen[w].mother) if x]
        return list(seen.values())

    def existing(self, ids):
        self._check()
        return set(ids) & set(self._all())

    def kits(self):
        self._check()
        out = []
        for k in self.rows:
            w = k.get("wikitree_id")
            if w in self.private:
                r = self.private[w]
                who = (r["given_names"], r["last_name_birth"], r["suffix"], r["gender"])
            elif w in DB:
                who = (DB[w].given_names or None, DB[w].last_name_birth or None, None, WIKITREE_SEX.get(w))
            else:
                raise AssertionError(f"kit {k['kit_id']} belongs to nobody ({w!r})")
            out.append(dict(k, first_name=who[0], surname=who[1], suffix=who[2], sex=who[3],
                            tags=sorted(self.ptags.get(w, []), key=str.lower)))
        return out

    # the private extension of the tree (wikitree.tree_private), in memory
    def people(self, ids):
        self._check()
        return {w: (w in self.private, (self.private[w]["gender"] or "") if w in self.private
                    else WIKITREE_SEX.get(w, "")) for w in ids if w in self._all()}

    def private_people(self):
        self._check()
        return [dict(r, placeholder=bool(re.search(r"-0[0-9]*$", r["wikitree_id"])),
                     ged_ids=sorted(k["ged_id"] for k in self.rows
                                    if k.get("wikitree_id") == r["wikitree_id"] and k["ged_id"]))
                for r in sorted(self.private.values(), key=lambda r: r["wikitree_id"].lower())]

    def insert_private(self, row):
        r = {f: (row.get(f) or None) for f in PRIVATE_FIELDS}
        r["is_living"] = r["is_living"] != "false"
        r["birth_year"] = int(r["birth_year"]) if r["birth_year"] else None
        self.private[row["wikitree_id"]] = {"wikitree_id": row["wikitree_id"], **r}

    def update_private(self, wikitree_id, values, clear):
        r = self.private[wikitree_id]
        for f in PRIVATE_FIELDS:
            if f in clear:
                r[f] = None
            elif values.get(f):
                v = values[f]
                r[f] = (v == "true") if f == "is_living" else int(v) if f == "birth_year" else v
        return True

    def _kit(self, kit_id):
        return next(k for k in self.rows if k["kit_id"] == kit_id)

    def link_kit(self, kit_id, wikitree_id):
        k = self._kit(kit_id)
        old = k["wikitree_id"]
        k["wikitree_id"] = wikitree_id
        self.add_person_tags(wikitree_id, self.ptags.get(old, []))      # as dna.place_kit does

    def rename_private(self, old, new):
        r = self.private.pop(old)
        self.private[new] = dict(r, wikitree_id=new)
        for c in self.private.values():
            for role in ("father", "mother"):
                if c[role] == old:
                    c[role] = new
        for k in self.rows:
            if k.get("wikitree_id") == old:
                k["wikitree_id"] = new
        if old in self.ptags:
            self.ptags[new] = self.ptags.pop(old)
        return (1, 0, 0)

    def delete_private(self, wikitree_id):
        return self.private.pop(wikitree_id, None) is not None

    # parent overrides (wikitree.tree_parent_overrides), in memory
    def parent_overrides(self):
        self._check()
        return [dict(o, in_wikitree=w in DB, wikitree_father=DB[w].father or None if w in DB else None,
                     wikitree_mother=DB[w].mother or None if w in DB else None)
                for w, o in sorted(self.overrides.items(), key=lambda x: x[0].lower())]

    def set_parent_override(self, wikitree_id, father, mother, note):
        old = self.overrides.get(wikitree_id, {})
        self.overrides[wikitree_id] = {"wikitree_id": wikitree_id, "father": father or None,
                                       "mother": mother or None, "note": note or old.get("note"),
                                       "created": old.get("created", "2026-11-15"),
                                       "updated": "2026-11-20"}

    def delete_parent_override(self, wikitree_id):
        return self.overrides.pop(wikitree_id, None) is not None

    def set_person_notes(self, wikitree_id, notes):
        assert wikitree_id in DB
        self.notes[wikitree_id] = notes

    def delete_person_notes(self, wikitree_id):
        return self.notes.pop(wikitree_id, None) is not None

    # one person (tree_person + WikiTree's dates)
    def person(self, wikitree_id):
        everyone = self._all()
        if wikitree_id not in everyone:
            return None
        p = everyone[wikitree_id]
        priv = self.private.get(wikitree_id)
        sex = self.people([wikitree_id])[wikitree_id][1] or None
        children = sorted(w for w, c in everyone.items() if wikitree_id in (c.father, c.mother))
        return {"wikitree_id": wikitree_id, "private": bool(priv),
                "placeholder": bool(re.search(r"-0[0-9]*$", wikitree_id)),
                "given_names": p.given_names or None, "last_name_birth": p.last_name_birth or None,
                "suffix": None, "sex": sex,
                "birth_date": None if priv else "1900-01-02", "birth_place": None,
                "death_date": None, "death_place": None,
                "is_living": bool(priv), "father": p.father or None, "mother": p.mother or None,
                "notes": priv["notes"] if priv else self.notes.get(wikitree_id), "children": children}

    # matches and segments: (kit1, kit2) -> {total_cm, segs}
    def kit_matches(self, ged_id):
        out = []
        for (a, b), m in self.matches.items():
            if ged_id in (a, b):
                out.append({"other": b if a == ged_id else a, "site": "GEDmatch"} | m)
        return out

    def match_segments(self, pairs):
        self._check()
        want = set(pairs)
        return {pr: {"site": "GEDmatch"} | dict(m) for pr, m in self.matches.items() if pr in want}

    # reconstructed ancestors, in memory: segment ids are made up from the pair and the
    # segment's place in it, which is enough for rows to point at each other
    def _segment_id(self, pair, i):
        return 1000 * (sorted(self.matches).index(pair) + 1) + i

    def kit_segments(self, kits=()):
        self._check()
        out = []
        for pair, m in sorted(self.matches.items()):
            if kits and pair[0] not in kits and pair[1] not in kits:
                continue
            row = {"ref_1": pair[0], "ref_2": pair[1], "site": m.get("site") or "GEDmatch",
                   "total_cm": str(m["total_cm"])}
            if not m["segs"]:
                out.append(row | {"segment_id": "", "chromosome": "", "start_pos": "",
                                  "end_pos": "", "cm": ""})
            for i, s in enumerate(m["segs"]):
                out.append(row | {"segment_id": str(self._segment_id(pair, i)),
                                  "chromosome": str(s[0]), "start_pos": str(s[1]),
                                  "end_pos": str(s[2]), "cm": str(s[3])})
        return out

    def _kit_ref(self, kit_id):
        k = next(r for r in self.rows if r["kit_id"] == kit_id)
        return k["ged_id"] or str(kit_id)

    def clear_reconstruction(self, kit_ids):
        self._check()
        before = len(self.reconstructed)
        self.reconstructed = [r for r in self.reconstructed if r["base_kit_id"] not in kit_ids]
        return before - len(self.reconstructed)

    def save_reconstruction(self, min_cm, max_gens, rows):
        self._check()
        at = "2026-12-17 00:00:00+00"
        for r in rows:
            key = (r["ancestor"].lower(), r["segment_id"], r["base_kit_id"])
            if any((x["ancestor"].lower(), x["segment_id"], x["base_kit_id"]) == key
                   for x in self.reconstructed):
                continue
            self.reconstructed.append(dict(r, built_at=at, min_cm=str(min_cm)))
        return len(rows)

    def prune_reconstructions(self):
        self._check()
        return 0

    # which copy a segment sits on (dna.segment_sides), in memory
    def save_segment_sides(self, kit_ids, rows, conflicts):
        self._check()
        self.sides = [r for r in getattr(self, "sides", []) if r["base_kit_id"] not in kit_ids]
        self.side_clashes = [c for c in getattr(self, "side_clashes", [])
                             if c["base_kit_id"] not in kit_ids]
        self.sides += [dict(r) for r in rows]
        self.side_clashes += [dict(c) for c in conflicts]
        return len(rows) + len(conflicts)

    def _segment(self, segment_id):
        for pair, m in sorted(self.matches.items()):
            for i, s in enumerate(m["segs"]):
                if self._segment_id(pair, i) == segment_id:
                    return pair, s, m.get("site") or "GEDmatch"
        raise KeyError(segment_id)

    def _other(self, pair, base_kit_id):
        base = self._kit_ref(base_kit_id)
        other = pair[0] if pair[1] == base else pair[1]
        return other, next((k["wikitree_id"] for k in self.rows
                            if (k["ged_id"] or str(k["kit_id"])) == other), "")

    def segment_sides(self, kit_ids):
        self._check()
        out = []
        for r in getattr(self, "sides", []):
            if r["base_kit_id"] not in kit_ids:
                continue
            pair, s, site = self._segment(r["segment_id"])
            kit, who = self._other(pair, r["base_kit_id"])
            out.append({"chromosome": str(s[0]), "start_pos": str(s[1]), "end_pos": str(s[2]),
                        "cm": str(s[3]), "match_person": who, "match_kit": kit,
                        "cluster": r["cluster"] or "", "side": r["side"] or "",
                        "strength": r["strength"] or "", "firm_links": str(r["firm_links"]),
                        "soft_links": str(r["soft_links"]),
                        "base_kit": self._kit_ref(r["base_kit_id"]), "site": site,
                        "segment_id": str(r["segment_id"])})
        return sorted(out, key=lambda r: (int(r["chromosome"]), int(r["start_pos"])))

    def side_conflicts(self, kit_ids):
        self._check()
        out = []
        for c in getattr(self, "side_clashes", []):
            if c["base_kit_id"] not in kit_ids:
                continue
            who = []
            for field in ("segment_a", "segment_b"):
                pair, _, _ = self._segment(c[field])
                who.append(self._other(pair, c["base_kit_id"]))
            out.append({"chromosome": str(c["chromosome"]), "start_pos": str(c["start_pos"]),
                        "end_pos": str(c["end_pos"]), "overlap_cm": str(c["overlap_cm"]),
                        "person_a": who[0][1], "person_b": who[1][1],
                        "kit_a": who[0][0], "kit_b": who[1][0],
                        "says": c["says"], "against": c["against"],
                        "base_kit": self._kit_ref(c["base_kit_id"])})
        return sorted(out, key=lambda r: (int(r["chromosome"]), int(r["start_pos"])))

    def reconstruction_rows(self, ancestor=""):
        self._check()
        by_id = {}
        for pair, m in sorted(self.matches.items()):
            for i, s in enumerate(m["segs"]):
                by_id[self._segment_id(pair, i)] = (pair, s, m.get("site") or "GEDmatch")
        out = []
        for r in self.reconstructed:
            if ancestor and r["ancestor"].lower() != ancestor.lower():
                continue
            pair, s, site = by_id[r["segment_id"]]
            base = self._kit_ref(r["base_kit_id"])
            other = pair[0] if pair[1] == base else pair[1]
            who = next((k["wikitree_id"] for k in self.rows
                        if (k["ged_id"] or str(k["kit_id"])) == other), "")
            out.append({"ancestor": r["ancestor"], "built_at": r["built_at"], "min_cm": r["min_cm"],
                        "segment_id": str(r["segment_id"]), "chromosome": str(s[0]),
                        "start_pos": str(s[1]), "end_pos": str(s[2]), "cm": str(s[3]),
                        "method": r["method"], "confidence": r["confidence"],
                        "lines": "" if r["lines"] is None else str(r["lines"]),
                        "copy": r.get("copy") or "", "reference_kit": r.get("reference_kit") or "",
                        "base_kit": base, "match_kit": other, "match_person": who, "site": site})
        return sorted(out, key=lambda r: (r["ancestor"], int(r["chromosome"]), int(r["start_pos"])))

    def settled_pairs(self, ged_ids):
        self._check()
        return {pr for pr, m in self.matches.items()
                if set(pr) <= set(ged_ids) and (m["segs"] or not m["total_cm"])}

    # editing kits
    def insert_kit(self, wikitree_id, site, values):
        kit_id = max(k["kit_id"] for k in self.rows) + 1
        self.rows.append({"kit_id": kit_id, "site": site or None, "wikitree_id": wikitree_id}
                         | {f: None for f in KIT_FIELDS})
        self.update_kit(kit_id, site, values, [])
        return kit_id

    def update_kit(self, kit_id, site, values, clear):
        k = self._kit(kit_id)
        for f in ("notes",) + SITE_FIELDS[site]:
            if f in clear:
                k[f] = None
            elif values.get(f):
                v = values[f]
                k[f] = v.upper() if f == "ged_id" else v
        return True

    def delete_kit(self, kit_id):
        before = len(self.rows)
        self.rows = [k for k in self.rows if k["kit_id"] != kit_id]
        return len(self.rows) < before

    def add_person_tags(self, wikitree_id, tags):
        have = self.ptags.setdefault(wikitree_id, [])
        have += [t for t in dict.fromkeys(tags) if t.casefold() not in {x.casefold() for x in have}]

    def remove_person_tags(self, wikitree_id, tags):
        drop = {t.casefold() for t in tags}
        self.ptags[wikitree_id] = [t for t in self.ptags.get(wikitree_id, []) if t.casefold() not in drop]

    def person_tags(self, wikitree_id):
        return sorted(self.ptags.get(wikitree_id, []), key=str.lower)

    def tags(self):
        self._check()
        counts: dict[str, list] = {}
        for ts in self.ptags.values():
            for t in ts:
                counts.setdefault(t.casefold(), [t, 0])[1] += 1
        for t in self.unused_tags:
            counts.setdefault(t.casefold(), [t, 0])
        return [tuple(v) for _, v in sorted(counts.items())]

    # people as one tree, for the web app
    def people_details(self, ids):
        self._check()
        out = []
        for w in ids:
            p = self.person(w)
            if p:
                out.append({k: p[k] for k in ("wikitree_id", "private", "placeholder", "given_names",
                                              "last_name_birth", "sex", "birth_date", "death_date",
                                              "birth_place", "death_place", "is_living", "father",
                                              "mother")} | {"last_name_current": None})
        return out

    def search_people(self, q):
        self._check()
        s = q["surname"].lower()
        hit = (lambda x: x.lower().startswith(s[:-1])) if s.endswith("*") else (lambda x: x.lower() == s)
        rows = [r for r in self.people_details(sorted(self._all()))
                if hit(r["last_name_birth"] or "")
                and (not q.get("given") or (r["given_names"] or "").lower().startswith(q["given"].lower()))]
        return rows[:q.get("limit") or 200]

    def script(self, sql):
        self.scripts = getattr(self, "scripts", []) + [sql]
        return ""

    # merging profiles (dna.merge_people): the moves that matter to the API, in memory
    merged = None                 # the last (duplicate, survivor, choices) given to merge_people

    def merge_extras(self, duplicate, survivor):
        self._check()
        side = {"reconstruction": None, "documented_ties": 0}
        kd = {k["ged_id"] for k in self.rows if k.get("wikitree_id") == duplicate and k["ged_id"]}
        ks = {k["ged_id"] for k in self.rows if k.get("wikitree_id") == survivor and k["ged_id"]}
        cross = [{"kit_1": a, "kit_2": b, "site": "GEDmatch", "total_cm": m["total_cm"]}
                 for (a, b), m in self.matches.items() if {a, b} & kd and {a, b} & ks]
        return {"duplicate": dict(side), "survivor": dict(side), "cross_matches": cross}

    def merge_people(self, duplicate, survivor, choices):
        self._check()
        self.merged = (duplicate, survivor, choices)
        moved = [k for k in self.rows if k.get("wikitree_id") == duplicate]
        for k in moved:
            k["wikitree_id"] = survivor
        self.add_person_tags(survivor, self.ptags.pop(duplicate, []))
        for r in self.private.values():
            for role in ("father", "mother"):
                if r[role] == duplicate:
                    r[role] = survivor
        if survivor in self.private:
            self.private[survivor].update(choices.get("private_set") or {})
        if choices.get("override"):
            o = choices["override"]
            self.set_parent_override(survivor, o.get("father"), o.get("mother"), o.get("note"))
        if choices.get("notes"):
            self.set_person_notes(survivor, choices["notes"])
        del self.private[duplicate]
        out = {"merge_id": 1, "merged_at": "2026-12-19 21:00:00+00", "kits": len(moved)}
        self.merge_log = getattr(self, "merge_log", []) + [dict(out, duplicate=duplicate, survivor=survivor,
                                                                summary={"kits": len(moved)})]
        return out

    def merges(self, wikitree_id=""):
        self._check()
        return [m for m in reversed(getattr(self, "merge_log", []))
                if not wikitree_id or wikitree_id in (m["duplicate"], m["survivor"])]

    # undo: what it does to the rows is in test_undo_sql.py
    change_log = ()
    undo_answer = {"unknown": True}

    def changes(self, limit=100):
        self._check()
        return list(self.change_log)[:limit]

    def undo_change(self, change_id, again=False):
        self._check()
        self.undone = (change_id, again)
        return dict(self.undo_answer)

    # ---- fetches from WikiTree: only the queue; the rest is in test_wikitree_sql.py ----

    def add_fetch_job(self, wikitree_id, reason):
        self._check()
        self.jobs = getattr(self, "jobs", [])
        self.jobs.append({"job_id": len(self.jobs) + 1, "wikitree_id": wikitree_id, "reason": reason,
                          "kind": "ancestors" if wikitree_id else "refresh", "state": "queued"})
        return self.jobs[-1]

    def fetch_status(self):
        return {"people": len(DB), "refreshed_at": None, "refresh": None,
                "fetches": getattr(self, "jobs", [])}

    def person_fetch(self, wikitree_id):
        return {"fetched_at": None, "father_on_wikitree": False, "mother_on_wikitree": False, "fetch": None}


def settings(**kw):
    return Settings(**kw)


@pytest.fixture
def tree():
    return FakeTree()


@pytest.fixture
def client(tree):
    return TestClient(create_app(settings(), tree), base_url="http://localhost")
