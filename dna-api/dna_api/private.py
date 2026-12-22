"""The private extension of the tree (wikitree.tree_private): people who cannot be recorded on
WikiTree or read back from it, usually living testers and their living parents. They are
used together with the WikiTree data as one tree (schema in ../db).

A private person has their real WikiTree ID if they have one, or else a made-up one: the
surname at birth, a hyphen, then a number with a leading zero (Tester-0001). WikiTree never
issues numbers with a leading zero, so a made-up ID cannot clash with a real one.

Every rule is checked here before anything is written, and a broken rule is an
`Invalid(status, title, detail)` whose detail says what to change.
"""
import csv
import io
import re

from .kits import find_kit, kit_label
from .tree import PRIVATE_FIELDS, Tree

PLACEHOLDER_RE = re.compile(r"-0[0-9]*$")

# API parameter -> tree_private column (the API says sex, as the kits do; the tree says gender).
PARAMS = {"given_names": "given_names", "last_name_birth": "last_name_birth", "suffix": "suffix",
          "sex": "gender", "birth_year": "birth_year", "is_living": "is_living",
          "father": "father", "mother": "mother", "notes": "notes"}
COLUMNS = ("wikitree_id", "placeholder", "given_names", "last_name_birth", "suffix", "sex",
           "birth_year", "is_living", "father", "mother", "ged_ids", "notes")


class Invalid(Exception):
    def __init__(self, status: int, title: str, detail: str):
        self.status, self.title, self.detail = status, title, detail


def resolve_person(tree: Tree, wikitree_id: str, variants: list[str]) -> str:
    """The exact WikiTree ID of someone in the tree (WikiTree data or private), trying each spelling."""
    found = tree.people(variants)
    hit = next((v for v in variants if v in found), None)
    if hit is None:
        priv = [r["wikitree_id"] for r in tree.private_people()
                if r["wikitree_id"].casefold() == wikitree_id.casefold()]
        if priv:
            return priv[0]
        raise Invalid(404, "Person not found",
                      f"{wikitree_id!r} is not in the WikiTree data or the private people. A living "
                      f"tester goes in the private tree first (addPrivatePerson).")
    return hit


def one_kit(kits: list[dict], kit: str) -> dict:
    row = find_kit(kits, kit)
    if row is None:
        raise Invalid(404, "Kit not found",
                      f"No kit {kit!r} (a GEDmatch number, or the kit_id of a kit that isn't "
                      f"a GEDmatch kit). searchKits lists them.")
    return row


def is_placeholder(wikitree_id: str) -> bool:
    return bool(PLACEHOLDER_RE.search(wikitree_id))


def name_part(surname: str) -> str:
    """The name part of a WikiTree ID for a surname: spaces become underscores, as on WikiTree
    (Le Breton -> Le_Breton)."""
    return re.sub(r"\s+", "_", surname.strip())


def next_placeholder(surname: str, taken: list[str]) -> str:
    """The next made-up ID for a surname: Surname-0001, -0002, ... (always a leading zero)."""
    name = name_part(surname)
    same = [w for w in taken if w.rpartition("-")[0].casefold() == name.casefold() and is_placeholder(w)]
    if same:
        name = same[0].rpartition("-")[0]          # keep the spelling already in use
    nums = [int(w.rpartition("-")[2]) for w in same]
    return f"{name}-0{max(nums, default=0) + 1:03d}"


def people_csv(rows: list[dict]) -> str:
    """Private people as CSV: a header row, then one row per person. Blank cells are unknown;
    booleans are yes/no; ged_ids are joined with ';'."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(COLUMNS)
    for r in rows:
        r = dict(r, sex=r.get("gender"))
        w.writerow([";".join(r.get(c) or []) if c == "ged_ids"
                    else ("yes" if r[c] else "no") if c in ("placeholder", "is_living")
                    else "" if r.get(c) is None else r[c] for c in COLUMNS])
    return buf.getvalue()


class PrivateTree:
    def __init__(self, tree: Tree):
        self.tree = tree

    def all(self) -> list[dict]:
        return self.tree.private_people()

    def one(self, wikitree_id: str) -> dict:
        row = next((r for r in self.all() if r["wikitree_id"].casefold() == wikitree_id.casefold()), None)
        if row is None:
            raise Invalid(404, "Private person not found",
                          f"No private person with wikitree_id {wikitree_id!r}. listPrivatePeople "
                          f"lists them all; people in the WikiTree data cannot be edited here.")
        return row

    # ---- checks --------------------------------------------------------------------------

    def _check_values(self, wikitree_id: str, v: dict[str, str]) -> None:
        if v.get("gender") and v["gender"].upper() not in ("M", "F"):
            raise Invalid(400, "Invalid parameter", f"sex must be M or F; got {v['gender']!r}.")
        if v.get("gender"):
            v["gender"] = v["gender"].upper()
        if v.get("birth_year") and not re.fullmatch(r"[0-9]{3,4}", v["birth_year"]):
            raise Invalid(400, "Invalid parameter", f"birth_year must be a year like 1952; got {v['birth_year']!r}.")
        if v.get("is_living"):
            flag = v["is_living"].strip().lower()
            if flag not in ("true", "false", "yes", "no"):
                raise Invalid(400, "Invalid parameter", f"is_living must be true or false; got {v['is_living']!r}.")
            v["is_living"] = "true" if flag in ("true", "yes") else "false"
        parents = {role: v[role] for role in ("father", "mother") if v.get(role)}
        if not parents:
            return
        found = self.tree.people(list(parents.values()))
        for role, p in parents.items():
            if p.casefold() == wikitree_id.casefold():
                raise Invalid(400, "Invalid parent", f"{wikitree_id} cannot be their own {role}.")
            if p not in found:
                raise Invalid(400, "Parent not found",
                              f"{role} {p!r} is not in the WikiTree data or the private people. "
                              f"Check the spelling and capitalisation, or add them first "
                              f"(addPrivatePerson) if they are private too.")
            want = "M" if role == "father" else "F"
            if found[p][1] and found[p][1] != want:
                raise Invalid(400, "Invalid parent", f"{role} {p} is recorded as sex {found[p][1]}.")
        # a parent must not already descend from this person (that would make a loop)
        ancestors = {x.wikitree_id.casefold() for x in self.tree.ancestry(list(parents.values()))}
        if wikitree_id.casefold() in ancestors:
            raise Invalid(400, "Invalid parent",
                          f"{wikitree_id} is already an ancestor of the {'/'.join(parents)} given, "
                          f"so this would make a loop in the tree.")

    # ---- changes -------------------------------------------------------------------------

    def add(self, wikitree_id: str | None, values: dict[str, str]) -> dict:
        rows = self.all()
        if wikitree_id:
            wikitree_id = wikitree_id.strip()
        else:
            if not values.get("last_name_birth"):
                raise Invalid(400, "Missing parameter",
                              "Give either wikitree_id (their real WikiTree ID) or last_name_birth, "
                              "from which a made-up ID like Tester-0001 is made.")
            wikitree_id = next_placeholder(values["last_name_birth"], [r["wikitree_id"] for r in rows])
        if any(r["wikitree_id"].casefold() == wikitree_id.casefold() for r in rows):
            raise Invalid(409, "Already a private person",
                          f"{wikitree_id} is already a private person; use updatePrivatePerson.")
        if self.tree.people([wikitree_id]):
            raise Invalid(409, "Already in the WikiTree data",
                          f"{wikitree_id} is in the WikiTree data, so it is not private. Add their "
                          f"kit to them as they are (addKit with this wikitree_id).")
        self._check_values(wikitree_id, values)
        self.tree.insert_private({"wikitree_id": wikitree_id} | values)
        return self.one(wikitree_id)

    def update(self, wikitree_id: str, values: dict[str, str], clear: list[str]) -> dict:
        wikitree_id = self.one(wikitree_id)["wikitree_id"]
        bad = [c for c in clear if c not in PARAMS]
        if bad:
            raise Invalid(400, "Invalid parameter",
                          f"clear names fields that are not there: {', '.join(bad)}. "
                          f"Fields: {', '.join(PARAMS)}.")
        both = [c for c in clear if values.get(PARAMS[c])]
        if both:
            raise Invalid(400, "Invalid parameter", f"{', '.join(both)} given and also cleared.")
        self._check_values(wikitree_id, values)
        self.tree.update_private(wikitree_id, values, [PARAMS[c] for c in clear])
        return self.one(wikitree_id)

    def rename(self, wikitree_id: str, new_id: str) -> dict:
        old = self.one(wikitree_id)["wikitree_id"]
        new_id = new_id.strip()
        if any(r["wikitree_id"].casefold() == new_id.casefold() for r in self.all()) or \
                self.tree.people([new_id]):
            raise Invalid(409, "ID in use", f"{new_id} is already someone in the tree.")
        self.tree.rename_private(old, new_id)
        return self.one(new_id)

    def delete(self, wikitree_id: str) -> None:
        row = self.one(wikitree_id)
        w = row["wikitree_id"]
        children = [r["wikitree_id"] for r in self.all() if w in (r.get("father"), r.get("mother"))]
        kits = [kit_label(k) for k in self.tree.kits() if k.get("wikitree_id") == w]
        if children or kits:
            raise Invalid(409, "Still in use",
                          f"{w} is still used by " + "; ".join(x for x in (
                              f"children {', '.join(children)}" if children else "",
                              f"kits {', '.join(kits)} (move them to another person with updateKit, "
                              f"or rename this one)" if kits else "") if x)
                          + ". Change those first.")
        self.tree.delete_private(w)


assert set(PARAMS.values()) == set(PRIVATE_FIELDS)
