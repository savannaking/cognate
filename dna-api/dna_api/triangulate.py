"""Triangulated segments, grouped by the ancestral line they came from.

A triangulated group is three or more kits that all share one stretch of one chromosome:
every pair inside the group has a stored segment covering it. The stretch reported is the
intersection of those pairwise segments, which is the piece that came down from the common
ancestor. Positions stay as stored, GRCh37 (build 37).

Attribution works from the tree, not the DNA. The candidates for a group are the people
every placed member descends from; `line` keeps the most recent of those, dropping any
candidate that is an ancestor of another, since the nearer one already accounts for the
segment. So a group's DNA came from the line's head or from someone above them. Whether
that pins it to a person depends on the tree: one person, a couple (autosomal DNA cannot
separate spouses), or several unrelated candidates, which is what endogamy produces.

The X (chromosome 23) is left out: it descends differently, so a group there would need
its own path rules.
"""
import csv
import io
from collections import deque

X = 23
SEGMENT_COLUMNS = ("line", "pin", "gens", "chromosome", "start_pos", "end_pos", "mb", "max_mb",
                   "min_pair_cm", "members", "lines", "variants", "kits")
SUMMARY_COLUMNS = ("line", "pin", "gens", "lines", "groups", "total_mb", "longest_mb", "kits")


def _merge(segs: list[list]) -> list[list]:
    """Overlapping reports of one segment merged, per chromosome: [[chr, start, end, cM], ...]
    sorted, the span covering both reports and the larger cM kept."""
    out: list[list] = []
    for c, start, end, cm in sorted((s[0], s[1], s[2], float(s[3])) for s in segs):
        cur = out[-1] if out else None
        if cur and cur[0] == c and start <= cur[2]:
            cur[2] = max(cur[2], end)
            cur[3] = max(cur[3], cm)
        else:
            out.append([c, start, end, cm])
    return out


def pair_segments(matches: dict, min_cm: float) -> dict[int, dict[tuple[str, str], list[list]]]:
    """{chromosome: {(kit1, kit2): [[start, end, cM], ...]}} for autosomal segments of at
    least min_cm, overlapping reports merged. Keys are ordered pairs as stored (kit1 < kit2)."""
    by_chrom: dict[int, dict[tuple[str, str], list[list]]] = {}
    for pair, m in matches.items():
        for c, start, end, cm in _merge(m["segs"]):
            if c == X or cm < min_cm:
                continue
            by_chrom.setdefault(c, {}).setdefault(pair, []).append([start, end, cm])
    return by_chrom


# Which site's reading of a pair to keep when it was compared on several: GEDmatch (its cM are
# the ones every other check uses), then MyHeritage (the same scale), then 23andMe (close, not
# yet checked against the others).
SITE_ORDER = {"GEDmatch": 2, "MyHeritage": 1, "23andMe": 0}


def _rank(m: dict) -> tuple:
    """How good a comparison is: segment detail first, then the site (SITE_ORDER), then the
    larger total."""
    return bool(m["segs"]), SITE_ORDER.get(m.get("site") or "", -1), m["total_cm"]


def _better(m: dict, than: dict | None) -> bool:
    """Whether comparison m beats `than`."""
    return than is None or _rank(m) > _rank(than)


def by_tester(matches: dict, testers: list[list[str]]) -> dict:
    """The kit-pair matches as tester-pair matches. Each tester is a list of their kits, main
    kit first, and is named by them joined with '=' (A100001=B200002). For each pair of
    testers the comparison kept is the best one between any of their kits (_better), so a pair
    that matched on GEDmatch and on MyHeritage (or 23andMe) is counted once, by its GEDmatch reading (the
    sites measure cM on different maps); a tester's own kits
    compared with each other are dropped, as they would triangulate with anything. Keys stay
    ordered pairs (name1 < name2)."""
    name = {k: "=".join(t) for t in testers for k in t}
    out: dict = {}
    for (a, b), m in matches.items():
        x, y = name.get(a, a), name.get(b, b)
        if x == y:
            continue
        key = (x, y) if x < y else (y, x)
        if _better(m, out.get(key)):
            out[key] = m
    return out


def _cliques(adj: dict[str, set[str]], least: int) -> list[frozenset[str]]:
    """Maximal cliques of at least `least` nodes (Bron-Kerbosch with a pivot)."""
    found: list[frozenset[str]] = []

    def expand(r: set[str], p: set[str], x: set[str]) -> None:
        if not p and not x:
            if len(r) >= least:
                found.append(frozenset(r))
            return
        if len(r) + len(p) < least:
            return
        pivot = max(p | x, key=lambda v: len(adj[v] & p))
        for v in list(p - adj[pivot]):
            expand(r | {v}, p & adj[v], x & adj[v])
            p = p - {v}
            x = x | {v}

    expand(set(), set(adj), set())
    return found


def groups(by_chrom: dict, min_overlap: int, min_members: int) -> list[dict]:
    """Every triangulated group: {chromosome, start_pos, end_pos, min_pair_cm, kits}.

    Within a chromosome, the segments' endpoints cut the chromosome into elementary
    intervals. Over one such interval the pairs that cover it form a graph; a maximal clique
    in it is a set of kits that all match each other there. The group's span is then the
    intersection of its members' pairwise segments, which is where the clique really holds,
    so the same group found from several elementary intervals collapses to one row."""
    out: dict[tuple, dict] = {}
    for c, pairs in by_chrom.items():
        cuts = sorted({pos for segs in pairs.values() for s in segs for pos in (s[0], s[1])})
        for lo, hi in zip(cuts, cuts[1:]):
            covering = {}
            for (a, b), segs in pairs.items():
                for start, end, cm in segs:
                    if start <= lo and end >= hi:
                        covering[(a, b)] = (start, end, cm)
                        break
            if len(covering) < min_members - 1:
                continue
            adj: dict[str, set[str]] = {}
            for a, b in covering:
                adj.setdefault(a, set()).add(b)
                adj.setdefault(b, set()).add(a)
            for clique in _cliques(adj, min_members):
                members = sorted(clique)
                spans = [covering[(a, b)] for i, a in enumerate(members) for b in members[i + 1:]]
                start, end = max(s[0] for s in spans), min(s[1] for s in spans)
                if end - start < min_overlap:
                    continue
                key = (c, frozenset(members), start, end)
                out[key] = {"chromosome": c, "start_pos": start, "end_pos": end,
                            "min_pair_cm": round(min(s[2] for s in spans), 1), "kits": members}
    return _undominated(list(out.values()))


def _undominated(found: list[dict]) -> list[dict]:
    """Drop a group when another has all of its kits and a span containing its own: that one
    says the same thing about more kits over more DNA."""
    kept = []
    for g in found:
        if not any(o is not g and set(g["kits"]) <= set(o["kits"])
                   and o["start_pos"] <= g["start_pos"] and o["end_pos"] >= g["end_pos"]
                   and (len(o["kits"]), o["end_pos"] - o["start_pos"]) > (len(g["kits"]), g["end_pos"] - g["start_pos"])
                   and o["chromosome"] == g["chromosome"] for o in found):
            kept.append(g)
    return kept


def _distance(parents: dict[str, set[str]], start: str, target: str) -> int | None:
    """Generations from `start` up to `target` by the shortest path, 0 if they are the same."""
    seen, queue = {start.lower()}, deque([(start.lower(), 0)])
    while queue:
        who, d = queue.popleft()
        if who == target.lower():
            return d
        for p in parents.get(who, ()):
            if p not in seen:
                seen.add(p)
                queue.append((p, d + 1))
    return None


def children_map(parents: dict[str, set[str]]) -> dict[str, set[str]]:
    """{parent: children}, the reverse of the tree's parent links (lower-case IDs)."""
    kids: dict[str, set[str]] = {}
    for child, ps in parents.items():
        for p in ps:
            kids.setdefault(p, set()).add(child)
    return kids


def _independent(people: list[str], heads: list[str], cat, kids: dict[str, set[str]]) -> int:
    """How many of the line head's children the members descend from.

    Testers who descend through one child are one line of evidence however many of them
    there are, so a group of siblings proves much less than a group of cousins. This is an
    upper bound: a member descending through two of the children counts for both."""
    through = set()
    for head in heads:
        for child in kids.get(head, ()):
            if any(child == w.lower() or child in cat.ancestors(w) for w in people):
                through.add(child)
    return len(through)


def attribute(group: dict, placed: dict[str, str], cat, kids: dict[str, set[str]]) -> dict:
    """Add line, pin, gens and lines to a group. `placed` maps kit -> WikiTree ID for the kits
    whose person the tree knows; members not in it are ignored here but stay in `kits`."""
    people = [placed[k] for k in group["kits"] if k in placed]
    if len(people) < 2:
        return group | {"line": "", "pin": "unplaced", "gens": "", "lines": ""}
    sets = [cat.ancestors(w) | {w.lower()} for w in people]
    common = set.intersection(*(set(s) for s in sets))
    recent = sorted(c for c in common if not any(o != c and c in cat.ancestors(o) for o in common))
    if not recent:
        return group | {"line": "", "pin": "none", "gens": "", "lines": ""}
    gens = [d for w in people for c in recent if (d := _distance(cat.parents, w, c)) is not None]
    spouses = len(recent) == 2 and bool(kids.get(recent[0], set()) & kids.get(recent[1], set()))
    pin = "person" if len(recent) == 1 else "couple" if spouses else "ambiguous"
    return group | {"line": "+".join(cat.spelling(c) for c in recent), "pin": pin,
                    "gens": min(gens) if gens else "",
                    "lines": _independent(people, recent, cat, kids)}


def collapse(found: list[dict]) -> list[dict]:
    """One group per region: overlapping groups of the same line on the same chromosome are
    the same piece of DNA seen through different subsets of the testers, which would otherwise
    fill the output with near-duplicate spans.

    The one kept is the group with the most members, then the widest span, because a group is
    only as good as the triangulation behind it. `variants` counts the others and `max_mb` is
    the widest span any of them reached, so a wider extent in some subset is still visible."""
    by_region: dict[tuple, list[dict]] = {}
    for g in sorted(found, key=lambda g: (g["line"], g["chromosome"], g["start_pos"])):
        key = (g["line"], g["chromosome"])
        cluster = by_region.get(key)
        if cluster and g["start_pos"] <= max(o["end_pos"] for o in cluster[-1]):
            cluster[-1].append(g)
        else:
            by_region.setdefault(key, []).append([g])
    out = []
    for clusters in by_region.values():
        for cluster in clusters:
            best = max(cluster, key=lambda g: (len(g["kits"]), g["end_pos"] - g["start_pos"]))
            widest = max(g["end_pos"] - g["start_pos"] for g in cluster)
            out.append(best | {"variants": len(cluster) - 1, "max_mb": round(widest / 1e6, 1)})
    return out


def rows(found: list[dict]) -> list[dict]:
    """Attributed groups as output rows, sorted by line, then chromosome and position."""
    out = [{"line": g["line"], "pin": g["pin"], "gens": g["gens"], "chromosome": g["chromosome"],
            "start_pos": g["start_pos"], "end_pos": g["end_pos"],
            "mb": round((g["end_pos"] - g["start_pos"]) / 1e6, 1), "max_mb": g.get("max_mb"),
            "min_pair_cm": g["min_pair_cm"], "members": len(g["kits"]),
            "lines": g["lines"], "variants": g.get("variants"),
            "kits": ";".join(g["kits"])} for g in found]
    out.sort(key=lambda r: (r["line"] == "", r["line"], r["chromosome"], r["start_pos"]))
    return out


def summary_rows(found: list[dict]) -> list[dict]:
    """One row per line: how many groups, how much DNA, and every kit involved."""
    by_line: dict[tuple, list[dict]] = {}
    for g in found:
        by_line.setdefault((g["line"], g["pin"], g["gens"], g["lines"]), []).append(g)
    out = []
    for (line, pin, gens, lines), gs in by_line.items():
        mb = [(g["end_pos"] - g["start_pos"]) / 1e6 for g in gs]
        kits = sorted({k for g in gs for k in g["kits"]})
        out.append({"line": line, "pin": pin, "gens": gens, "lines": lines, "groups": len(gs),
                    "total_mb": round(sum(mb), 1), "longest_mb": round(max(mb), 1),
                    "kits": ";".join(kits)})
    out.sort(key=lambda r: (r["line"] == "", -r["total_mb"], r["line"]))
    return out


def csv_text(columns, rows_) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(columns)
    for r in rows_:
        w.writerow(["" if r.get(c) is None else r[c] for c in columns])
    return buf.getvalue()
