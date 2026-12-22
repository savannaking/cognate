"""Parent overrides: parent links for people in the WikiTree data that were made or corrected
on WikiTree but are not in the data here yet. The tree functions apply them over WikiTree's own
parents everywhere (the schema, in ../db), so a link counts as soon as it is made on WikiTree.

Each row's status compares it with what the WikiTree data itself records:
  pending                         no parent there yet
  WikiTree caught up, can delete  the same parents; the row does nothing
  WikiTree disagrees              a different parent (the override still wins)
  not in the WikiTree data        the person is gone from it (merged or renamed on WikiTree)
Only the parents the override sets are compared.

Setting the parents the WikiTree data already has takes an existing override off, so a wrong one can be
put right by entering the correct parents ("removed (WikiTree has these)" in the answer). With
no override there is nothing to change, and it is refused.

Broken rules are `Invalid(status, title, detail)` (see private.py).
"""
import csv
import io
from collections.abc import Callable

from .private import Invalid
from .tree import Tree

COLUMNS = ("wikitree_id", "father", "mother", "status", "wikitree_father", "wikitree_mother",
           "created", "updated", "note")
PENDING, CAUGHT_UP, DISAGREES, GONE = ("pending", "WikiTree caught up, can delete", "WikiTree disagrees",
                                       "not in the WikiTree data")
REMOVED = "removed (WikiTree has these)"


def status(row: dict) -> str:
    if not row.get("in_wikitree"):
        return GONE
    pairs = [(row[r], row[f"wikitree_{r}"]) for r in ("father", "mother") if row.get(r)]
    if any(has and has != want for want, has in pairs):
        return DISAGREES
    if all(has == want for want, has in pairs):
        return CAUGHT_UP
    return PENDING


def overrides_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(COLUMNS)
    for r in rows:
        r = dict(r, status=r.get("status") or status(r))
        w.writerow(["" if r.get(c) is None else r[c] for c in COLUMNS])
    return buf.getvalue()


class ParentOverrides:
    def __init__(self, tree: Tree, variants: Callable[[str], list[str]]):
        self.tree, self.variants = tree, variants

    def all(self) -> list[dict]:
        return self.tree.parent_overrides()

    def one(self, wikitree_id: str) -> dict:
        row = next((r for r in self.all() if r["wikitree_id"].casefold() == wikitree_id.casefold()), None)
        if row is None:
            raise Invalid(404, "Override not found",
                          f"No parent override for {wikitree_id!r}. listParentOverrides lists them.")
        return row

    def _find(self, wikitree_id: str) -> tuple[str, bool, str] | None:
        """(exact ID, private, sex) of someone in the tree, trying capitalisations."""
        found = self.tree.people(self.variants(wikitree_id))
        if not found:
            return None
        w = next(iter(found))
        return w, *found[w]

    def set(self, wikitree_id: str, father: str | None, mother: str | None, note: str | None) -> dict:
        if not father and not mother:
            raise Invalid(400, "Missing parameter", "Give father, mother or both.")
        who = self._find(wikitree_id)
        if who is None:
            raise Invalid(404, "Person not found",
                          f"{wikitree_id!r} is not in the WikiTree data. An override is for someone "
                          f"in the WikiTree data whose parents changed on WikiTree; check the spelling.")
        w, private, _ = who
        if private:
            raise Invalid(400, "Private person",
                          f"{w} is a private person; set their parents with updatePrivatePerson.")
        parents = {}
        for role, given in (("father", father), ("mother", mother)):
            if not given:
                continue
            p = self._find(given)
            if p is None:
                raise Invalid(404, "Parent not found",
                              f"{role} {given!r} is not in the WikiTree data or the private people. "
                              f"Add them first (addPrivatePerson).")
            pw, _, sex = p
            if pw == w:
                raise Invalid(400, "Invalid parent", f"{w} cannot be their own {role}.")
            want = "M" if role == "father" else "F"
            if sex and sex != want:
                raise Invalid(400, "Invalid parent", f"{role} {pw} is recorded as sex {sex}.")
            parents[role] = pw
        if w.casefold() in {x.wikitree_id.casefold() for x in self.tree.ancestry(list(parents.values()))}:
            raise Invalid(400, "Invalid parent",
                          f"{w} is already an ancestor of the {'/'.join(parents)} given, so this "
                          f"would make a loop in the tree.")
        old = next((r for r in self.all() if r["wikitree_id"] == w), None)
        if self._wikitree_has(w, parents, old):
            if old is not None:                 # the override is what's wrong: WikiTree is right
                self.tree.delete_parent_override(w)
                return dict(old, father=parents.get("father"), mother=parents.get("mother"),
                            status=REMOVED)
            raise Invalid(409, "Already in the WikiTree data",
                          f"WikiTree already records {', '.join(f'{r} {p}' for r, p in parents.items())} "
                          f"for {w}; no override is needed.")
        self.tree.set_parent_override(w, parents.get("father", ""), parents.get("mother", ""), note or "")
        return self.one(w)

    def _wikitree_has(self, w: str, parents: dict[str, str], old: dict | None) -> bool:
        """Whether the WikiTree data itself already has these parents (`old`: the person's override, if any)."""
        if old is not None:
            has = {"father": old["wikitree_father"], "mother": old["wikitree_mother"]}
        else:
            p = self.tree.person(w) or {}      # no override yet: tree_person is WikiTree's
            has = {"father": p.get("father"), "mother": p.get("mother")}
        return all(has[r] == p for r, p in parents.items())

    def delete(self, wikitree_id: str) -> str:
        w = self.one(wikitree_id)["wikitree_id"]
        self.tree.delete_parent_override(w)
        return w
