"""Every way two people in the tree are related, closest first, and how complete a person's
own tree is.

A relationship is one ancestral line the two share: a most recent common ancestor, or a
couple (two most recent common ancestors who had a child together). More distant common
ancestors above a line are left out, because the nearer one already accounts for that
relationship; what is listed is every *independent* line, which is what endogamy produces
and what segment attribution has to reckon with.

A line through one person where the couple is known is a half relationship: the two descend
from him and not from his wife, or the other way round. That is the only thing autosomal DNA
can use to name one person rather than a couple, so it is reported on its own column.

`paths` counts the distinct descent paths from a person up to the line's head. More than one
means their own tree loops back on itself (pedigree collapse), and the relationship is
closer in effect than its label says.

Tree completeness is counted as pedigree places: generation g has 2**g places, and `known`
is how many of them the tree fills. A thin tree is why a match can look like it shares only
one line with you when it shares several you have not found, so it is reported next to the
relationships rather than left for the reader to guess at.
"""
import csv
import io
from collections import deque

RELATIONSHIP_COLUMNS = ("rank", "relationship", "half", "ancestors", "names", "a_gens", "b_gens",
                        "a_side", "b_side", "a_paths", "b_paths")
COMPLETENESS_COLUMNS = ("generation", "slots", "known", "percent", "distinct_people")

PLACE_CAP = 100_000          # places counted per generation, so a loop cannot run away
ORDINALS = {1: "1st", 2: "2nd", 3: "3rd"}


def ordinal(n: int) -> str:
    return ORDINALS.get(n, f"{n}th")


def greats(n: int, base: str, sep: str = "") -> str:
    """`n` generations above a grandparent-style term: 0 grandparent, 1 great-grandparent.
    `sep` goes between grand and the term, for the ones written with a hyphen (grand-aunt)."""
    if n == 0:
        return f"grand{sep}{base}"
    if n == 1:
        return f"great-grand{sep}{base}"
    return f"{ordinal(n - 1)} great-grand{sep}{base}"


def label(a_gens: int, b_gens: int) -> str:
    """The relationship in words, from a's side: a is `a_gens` generations below the line's
    head and b is `b_gens` below it."""
    if a_gens == 0 and b_gens == 0:
        return "same person"
    if a_gens == 0:
        return "child" if b_gens == 1 else greats(b_gens - 2, "child")
    if b_gens == 0:
        return "parent" if a_gens == 1 else greats(a_gens - 2, "parent")
    if a_gens == 1 and b_gens == 1:
        return "sibling"
    if a_gens == 1:
        return "nephew or niece" if b_gens == 2 else greats(b_gens - 3, "nephew or niece", "-")
    if b_gens == 1:
        return "aunt or uncle" if a_gens == 2 else greats(a_gens - 3, "aunt or uncle", "-")
    cousin = min(a_gens, b_gens) - 1
    removed = abs(a_gens - b_gens)
    out = f"{ordinal(cousin)} cousin"
    if removed == 1:
        return out + " once removed"
    if removed == 2:
        return out + " twice removed"
    if removed:
        return out + f" {removed} times removed"
    return out


def climb(parents: dict[str, set[str]], root: str, max_gens: int) -> dict[str, int]:
    """{ancestor: generations up by the shortest path} for everyone above `root` within
    `max_gens`, the root itself at 0. Lower-case IDs throughout."""
    start = root.lower()
    seen = {start: 0}
    queue = deque([start])
    while queue:
        who = queue.popleft()
        gen = seen[who]
        if gen >= max_gens:
            continue
        for p in parents.get(who, ()):
            if p not in seen:
                seen[p] = gen + 1
                queue.append(p)
    return seen


def path_counts(parents: dict[str, set[str]], gens: dict[str, int]) -> dict[str, int]:
    """How many distinct descent paths reach each ancestor from the root, counted over the
    generations `climb` found. Nodes are taken shallowest first, so a parent is always
    counted after every child that leads to it."""
    count = {w: 0 for w in gens}
    root = next(w for w, g in gens.items() if g == 0)
    count[root] = 1
    for who in sorted(gens, key=lambda w: gens[w]):
        for p in parents.get(who, ()):
            if p in count and gens[p] > gens[who]:
                count[p] = min(count[p] + count[who], PLACE_CAP)
    return count


def ancestors_of(parents: dict[str, set[str]], who: str, memo: dict) -> frozenset[str]:
    """Everyone above this person (not including them), as lower-case IDs."""
    w = who.lower()
    if w not in memo:
        seen, todo = set(), list(parents.get(w, ()))
        while todo:
            p = todo.pop()
            if p not in seen and p != w:
                seen.add(p)
                todo.extend(parents.get(p, ()))
        memo[w] = frozenset(seen)
    return memo[w]


def side(parents: dict[str, set[str]], who: str, head: str) -> str:
    """Which of this person's parents the line comes through: their names as recorded, joined
    by '+' when it is both (the line reaches them from each side)."""
    memo: dict = {}
    out = []
    for p in sorted(parents.get(who.lower(), ())):
        if p == head or head in ancestors_of(parents, p, memo):
            out.append(p)
    return "+".join(out)


def lines(parents: dict[str, set[str]], a: str, b: str, max_gens: int) -> list[dict]:
    """Every independent line the two share, closest first. Each is a most recent common
    ancestor or a couple of them, with the generations and descent paths from each side."""
    up_a, up_b = climb(parents, a, max_gens), climb(parents, b, max_gens)
    paths_a, paths_b = path_counts(parents, up_a), path_counts(parents, up_b)
    common = set(up_a) & set(up_b)
    if not common:
        return []
    memo: dict = {}
    recent = {c for c in common
              if not any(o != c and c in ancestors_of(parents, o, memo) for o in common)}
    # a couple: two heads who had a child together, which DNA cannot tell apart
    kids: dict[str, set[str]] = {}
    for child, ps in parents.items():
        for p in ps:
            if p in recent:
                kids.setdefault(p, set()).add(child)
    groups: list[list[str]] = []
    taken: set[str] = set()
    for head in sorted(recent):
        if head in taken:
            continue
        mate = next((o for o in sorted(recent) if o != head and o not in taken
                     and kids.get(head, set()) & kids.get(o, set())), None)
        group = [head, mate] if mate else [head]
        taken.update(group)
        groups.append(group)
    out = []
    for group in groups:
        head = group[0]
        out.append({"heads": group, "half": len(group) == 1,
                    "a_gens": min(up_a[h] for h in group), "b_gens": min(up_b[h] for h in group),
                    # a couple is one line, so their paths are not added up
                    "a_paths": max(paths_a.get(h, 0) for h in group),
                    "b_paths": max(paths_b.get(h, 0) for h in group),
                    "a_side": side(parents, a, head), "b_side": side(parents, b, head)})
    out.sort(key=lambda r: (max(r["a_gens"], r["b_gens"]), r["a_gens"] + r["b_gens"],
                            r["heads"][0]))
    return out


def rows(found: list[dict], spelling, naming) -> list[dict]:
    """The lines as output rows. `spelling` gives an ID as the tree writes it, `naming` gives
    a person's name for display."""
    out = []
    for rank, r in enumerate(found, 1):
        direct = r["a_gens"] == 0 or r["b_gens"] == 0      # one is the other's ancestor
        out.append({"rank": rank, "relationship": label(r["a_gens"], r["b_gens"]),
                    "half": "" if direct else "yes" if r["half"] else "no",
                    "ancestors": "+".join(spelling(h) for h in r["heads"]),
                    "names": " + ".join(naming(h) for h in r["heads"]),
                    "a_gens": r["a_gens"], "b_gens": r["b_gens"],
                    "a_side": "+".join(spelling(w) for w in r["a_side"].split("+") if w),
                    "b_side": "+".join(spelling(w) for w in r["b_side"].split("+") if w),
                    "a_paths": r["a_paths"], "b_paths": r["b_paths"]})
    return out


def places(parents: dict[str, set[str]], root: str, generations: int) -> list[list[str]]:
    """The pedigree's places, generation by generation: [[id, ...], ...] with generation 0
    holding the root alone. One person can hold several places (pedigree collapse), so these
    are lists, capped at PLACE_CAP per generation."""
    out = [[root.lower()]]
    for _ in range(generations):
        nxt = [p for w in out[-1] for p in sorted(parents.get(w, ()))]
        if not nxt:
            break
        out.append(nxt[:PLACE_CAP])
    return out


def completeness_rows(by_gen: list[list[str]]) -> list[dict]:
    """How full each generation of a pedigree is: its places against the 2**g it could hold."""
    out = []
    for gen, holders in enumerate(by_gen):
        if gen == 0:
            continue
        slots = 2 ** gen
        known = len(holders)
        out.append({"generation": gen, "slots": slots, "known": known,
                    "percent": round(100 * min(known, slots) / slots, 1),
                    "distinct_people": len(set(holders))})
    return out


def csv_text(columns, rows_) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(columns)
    for r in rows_:
        w.writerow(["" if r.get(c) is None else r[c] for c in columns])
    return buf.getvalue()
