"""The kits (read fresh from dna.kits on every request) and the family tree above them
(cached, since fetching it takes ~2 s).

Most testers are living people, and living people are not in the WikiTree data, so a
tester is usually a private person (wikitree.tree_private), with their parents and any
in-between living people recorded there. The tree used here is every ancestor of the kits'
people, fetched in one query that reads the WikiTree data, its private extension and the
parent overrides (links made on WikiTree that the WikiTree data doesn't have yet) as one tree.

The ancestry is re-fetched when the set of people to look up changes, after a change to the
private people or overrides (invalidate), or after Settings.cache_seconds.
"""
import threading
import time
from dataclasses import dataclass, field

from .config import Settings
from .kits import KitRecord
from .tree import Tree


@dataclass
class Catalog:
    kits: dict[int, KitRecord]                                          # by kit_id
    parents: dict[str, set[str]] = field(default_factory=dict)          # lower-case IDs
    names: dict[str, str] = field(default_factory=dict)                 # lower-case ID -> as written
    _anc: dict[str, frozenset[str]] = field(default_factory=dict)

    def link(self, child: str, parents: list[str]) -> None:
        self.parents.setdefault(child.lower(), set()).update(p.lower() for p in parents if p)
        for who in (child, *parents):
            if who:
                self.names.setdefault(who.lower(), who)

    def spelling(self, wikitree_id: str) -> str:
        """The ID as the tree writes it (the lower-case keys are only for matching)."""
        return self.names.get(wikitree_id.lower(), wikitree_id)

    def knows(self, wikitree_id: str) -> bool:
        w = wikitree_id.lower()
        return w in self.parents or any(w in ps for ps in self.parents.values())

    def ancestors(self, wikitree_id: str) -> frozenset[str]:
        """Lower-case IDs of everyone this person descends from (not including them)."""
        w = wikitree_id.lower()
        if w not in self._anc:
            seen, todo = set(), list(self.parents.get(w, ()))
            while todo:
                p = todo.pop()
                if p not in seen and p != w:
                    seen.add(p)
                    todo.extend(self.parents.get(p, ()))
            self._anc[w] = frozenset(seen)
        return self._anc[w]


class CatalogCache:
    def __init__(self, s: Settings, tree: Tree):
        self.s, self.tree = s, tree
        self._lock = threading.Lock()
        self._ancestry, self._key, self._at = None, None, 0.0

    def invalidate(self) -> None:
        """Re-read the ancestry next time (after a change to the private people)."""
        with self._lock:
            self._ancestry = None

    def get(self) -> Catalog:
        kits = {}
        for row in self.tree.kits():
            k = KitRecord.from_row(row)
            kits[k.kit_id] = k
        seeds = frozenset(k.wikitree_id for k in kits.values() if k.wikitree_id)
        with self._lock:
            if self._ancestry is None or seeds != self._key or time.monotonic() - self._at > self.s.cache_seconds:
                self._ancestry = self.tree.ancestry(sorted(seeds))
                self._key, self._at = seeds, time.monotonic()
            ancestry = self._ancestry
        cat = Catalog(kits)
        for p in ancestry:
            cat.link(p.wikitree_id, [p.father, p.mother])
        return cat
