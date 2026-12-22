"""Merging a duplicate profile into the one that stays (the survivor).

The usual case: someone was added here first (a placeholder like Surname-0001, made for a kit
or a parent) and later found or made on WikiTree, or two private profiles turn out to be one
person. The duplicate is always private: two WikiTree profiles are merged on WikiTree. The
survivor can be private or in the WikiTree data.

`preview` shows what each side holds and what a merge would do, and lists every field where
the two disagree. `merge` refuses until each real disagreement has been decided (take the
duplicate's value, keep the survivor's, or, for notes, keep both), so nothing is overwritten
without being asked. The database does the rest in one transaction (dna.merge_people,
db/changes/0009_person_merges.sql) and keeps a copy of every row it changed in
dna.person_merges.
"""
import re

from .kits import kit_label
from .private import Invalid, PrivateTree
from .tree import Tree

# (field as the API names it, tree_private column, label shown)
FIELDS = (("given_names", "given_names", "Given names"),
          ("last_name_birth", "last_name_birth", "Surname at birth"),
          ("suffix", "suffix", "Suffix"),
          ("sex", "gender", "Sex"),
          ("birth_year", "birth_year", "Birth year"),
          ("is_living", "is_living", "Living"),
          ("father", "father", "Father"),
          ("mother", "mother", "Mother"),
          ("notes", "notes", "Notes"))
FIELD_NAMES = [f for f, _, _ in FIELDS]
PARENTS = ("father", "mother")


def _year(v) -> str:
    m = re.search(r"[0-9]{3,4}", str(v or ""))
    return m.group(0) if m else ""


def field_value(p: dict, field: str) -> str:
    """A profile's value for a merge field, as text ('' for unknown)."""
    if field == "birth_year":
        return _year(p.get("birth_date"))
    if field == "is_living":
        v = p.get("is_living")
        return "" if v is None else ("yes" if v in (True, "true", "yes") else "no")
    v = p.get(field)
    return "" if v is None else str(v).strip()


class Merger:
    def __init__(self, tree: Tree, private: PrivateTree, find_person):
        self.tree = tree
        self.private = private
        self.find_person = find_person      # WikiTree ID (any case) -> profile, or Problem 404

    # ---- what each side holds ------------------------------------------------------------

    def _side(self, p: dict, extras: dict) -> dict:
        w = p["wikitree_id"]
        kits = [k for k in self.tree.kits() if k.get("wikitree_id") == w]
        return {"wikitree_id": w, "private": bool(p.get("private")),
                "placeholder": bool(p.get("placeholder")),
                "name": " ".join(x for x in (p.get("given_names"), p.get("last_name_birth"),
                                             p.get("suffix")) if x),
                "fields": {f: field_value(p, f) for f in FIELD_NAMES},
                "birth_place": p.get("birth_place") or "", "death_date": p.get("death_date") or "",
                "kits": [{"kit": kit_label(k), "site": k.get("site") or "", "managed": bool(k.get("managed"))}
                         for k in sorted(kits, key=lambda k: k["kit_id"])],
                "tags": sorted(self.tree.person_tags(w), key=str.casefold),
                "children": list(p.get("children") or []),
                "reconstruction": extras.get("reconstruction"),
                "documented_ties": int(extras.get("documented_ties") or 0)}

    def _people(self, duplicate: str, survivor: str) -> tuple[dict, dict]:
        d = self.find_person(duplicate)
        s = self.find_person(survivor)
        if d["wikitree_id"] == s["wikitree_id"]:
            raise Invalid(400, "Same person", f"{d['wikitree_id']} was given as both the duplicate "
                                              f"and the survivor.")
        return d, s

    def _blocked(self, d: dict, s: dict) -> str:
        dw, sw = d["wikitree_id"], s["wikitree_id"]
        if not d.get("private"):
            return (f"{dw} is a WikiTree profile. Only a private profile can be merged away here; "
                    f"merge WikiTree profiles on WikiTree (or pick {dw} as the one that stays).")
        if dw.casefold() in {a.wikitree_id.casefold() for a in self.tree.ancestry([sw]) if a.wikitree_id != sw}:
            return f"{dw} is an ancestor of {sw}, so merging them would make a loop in the tree."
        if sw.casefold() in {a.wikitree_id.casefold() for a in self.tree.ancestry([dw]) if a.wikitree_id != dw}:
            return f"{sw} is an ancestor of {dw}, so merging them would make a loop in the tree."
        return ""

    def preview(self, duplicate: str, survivor: str) -> dict:
        d, s = self._people(duplicate, survivor)
        extras = self.tree.merge_extras(d["wikitree_id"], s["wikitree_id"])
        dup = self._side(d, extras.get("duplicate") or {})
        surv = self._side(s, extras.get("survivor") or {})
        fields = self._fields(dup, surv)
        return {"duplicate": dup, "survivor": surv, "fields": fields,
                "cross_matches": extras.get("cross_matches") or [],
                "warnings": self._warnings(dup, surv, fields, extras.get("cross_matches") or []),
                "blocked": self._blocked(d, s),
                "needs_choice": [f["field"] for f in fields if f["needs_choice"]]}

    def _fields(self, dup: dict, surv: dict) -> list[dict]:
        out = []
        for f, _, label in FIELDS:
            a, b = dup["fields"][f], surv["fields"][f]
            # a WikiTree survivor's own fields come from the WikiTree data; only its parents can be set
            # here (as a parent override)
            editable = surv["private"] or f in PARENTS
            if a == b:
                status = "same"
            elif not a:
                status = "keep"
            elif not b:
                status = "fill"
            else:
                status = "conflict"
            default = {"same": "survivor", "keep": "survivor", "fill": "duplicate",
                       "conflict": "both" if f == "notes" else ""}[status]
            if not editable:
                default = "survivor"
            out.append({"field": f, "label": label, "duplicate": a, "survivor": b,
                        "status": status, "editable": editable, "default": default,
                        "needs_choice": editable and status == "conflict" and f != "notes"})
        return out

    @staticmethod
    def _warnings(dup: dict, surv: dict, fields: list[dict], cross: list[dict]) -> list[str]:
        out = []
        dw, sw = dup["wikitree_id"], surv["wikitree_id"]
        for site in sorted({k["site"] for k in dup["kits"] if k["site"]}
                           & {k["site"] for k in surv["kits"] if k["site"]}):
            both = [k["kit"] for k in surv["kits"] + dup["kits"] if k["site"] == site]
            out.append(f"{sw} will have {len(both)} {site} kits ({', '.join(both)}). One kit per "
                       f"person per site is the rule: delete or move the extra one after merging.")
        for m in cross:
            out.append(f"Kits {m['kit_1']} and {m['kit_2']} have a stored {m['site']} comparison "
                       f"({m['total_cm']:g} cM) and would both be {sw}'s. That is the same person "
                       f"twice (a duplicate kit) or two different people: look before merging.")
        if dup["reconstruction"] and surv["reconstruction"]:
            out.append(f"Both have a reconstruction: {sw}'s stays and {dw}'s is dropped. "
                       f"Run it again for {sw} after merging, since the tree changed.")
        elif dup["reconstruction"]:
            out.append(f"{dw}'s reconstruction moves to {sw}. Run it again after merging, since "
                       f"the tree changed.")
        elif surv["reconstruction"]:
            out.append(f"{sw}'s reconstruction predates the merge. Run it again after merging.")
        if not surv["private"]:
            fix = [f for f in fields if not f["editable"] and f["status"] in ("conflict", "fill")
                   and f["field"] != "notes"]
            if fix:
                out.append(f"{sw} is a WikiTree profile, so its own details come from the WikiTree data: "
                           + "; ".join(f"{f['label'].lower()} is {f['survivor'] or 'blank'} there, "
                                       f"{f['duplicate']} here" for f in fix)
                           + ". Change them on WikiTree if this one is right.")
            if dup["fields"]["notes"]:
                out.append(f"{dw}'s notes have nowhere to go on a WikiTree profile. They stay in "
                           f"the merge record (listMerges); copy them to WikiTree if you need them.")
        return out

    # ---- the merge ---------------------------------------------------------------------------

    def merge(self, duplicate: str, survivor: str, take: list[str], keep: list[str],
              both: list[str]) -> dict:
        pv = self.preview(duplicate, survivor)
        if pv["blocked"]:
            raise Invalid(409, "Can't merge these two", pv["blocked"])
        dw, sw = pv["duplicate"]["wikitree_id"], pv["survivor"]["wikitree_id"]
        given = take + keep + both
        bad = [x for x in given if x.casefold() not in FIELD_NAMES]
        if bad:
            raise Invalid(400, "Invalid parameter",
                          f"Not a field to choose: {', '.join(bad)}. Fields: {', '.join(FIELD_NAMES)}.")
        twice = sorted({x for x in given if given.count(x) > 1})
        if twice:
            raise Invalid(400, "Invalid parameter", f"Chosen more than once: {', '.join(twice)}.")
        if [x for x in both if x != "notes"]:
            raise Invalid(400, "Invalid parameter", "Only notes can keep both values (both=notes).")
        chosen = {x.casefold(): "duplicate" for x in take} | {x.casefold(): "survivor" for x in keep} \
            | {x.casefold(): "both" for x in both}
        missing = [x for x in pv["needs_choice"] if x.casefold() not in chosen]
        if missing:
            raise Invalid(409, "Choose first",
                          f"{dw} and {sw} disagree on {', '.join(missing)}. Say which to keep for "
                          f"each: take=<fields> uses {dw}'s value, keep=<fields> keeps {sw}'s. "
                          f"previewMerge shows both.")

        final = {}
        for f in pv["fields"]:
            if not f["editable"]:
                continue
            pick = chosen.get(f["field"], f["default"])
            a, b = f["duplicate"], f["survivor"]
            if pick == "both":
                v = "\n\n".join(x for x in (b, a) if x)
            elif pick == "duplicate":
                v = a or b
            else:
                v = b
            if v != b:
                final[f["field"]] = v
        choices: dict = {}
        if pv["survivor"]["private"]:
            values = {col: final[f] for f, col, _ in FIELDS if f in final}
            if "is_living" in values:
                values["is_living"] = "true" if values["is_living"] == "yes" else "false"
            check = {k: v for k, v in values.items() if v}
            self.private._check_values(sw, check)        # parents exist, sexes fit, no loop
            values.update(check)
            choices["private_set"] = {k: (v if v != "" else None) for k, v in values.items()}
        elif any(p in final for p in PARENTS):
            parents = {p: final.get(p, pv["survivor"]["fields"][p]) for p in PARENTS}
            self._check_parents(sw, parents)
            choices["override"] = parents | {"note": f"merged {dw} into {sw}"}
        result = self.tree.merge_people(dw, sw, choices)
        result.update(duplicate=dw, survivor=sw, warnings=pv["warnings"],
                      message=f"Merged {dw} into {sw}. Every row it changed is kept in the merge "
                              f"record (listMerges).")
        return result

    def _check_parents(self, w: str, parents: dict[str, str]) -> None:
        named = {r: p for r, p in parents.items() if p}
        found = self.tree.people(list(named.values()))
        for role, p in named.items():
            if p not in found:
                raise Invalid(400, "Parent not found", f"{role} {p!r} is not in the tree.")
            want = "M" if role == "father" else "F"
            if found[p][1] and found[p][1] != want:
                raise Invalid(400, "Invalid parent", f"{role} {p} is recorded as sex {found[p][1]}.")
        if w.casefold() in {x.wikitree_id.casefold() for x in self.tree.ancestry(list(named.values()))}:
            raise Invalid(400, "Invalid parent",
                          f"{w} is already an ancestor of the {'/'.join(named)} chosen, so this "
                          f"would make a loop in the tree.")
