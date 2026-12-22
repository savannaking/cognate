"""Reading stored comparisons (dna.matches, dna.segments) for one kit.

Comparisons come from the sites whose downloads give segments: GEDmatch and MyHeritage. A
kit is compared only with kits on its own site, and each site's cM are as that site reported
them, with no scaling, so they are never added across sites.

The same segment is often stored twice, once from each person's download, so overlapping
segments on a chromosome are merged before anything is added up. cM are as GEDmatch reported them, with no scaling.

A pair with a dna.matches row was compared. With segments, its result comes from them; with
none, a total of 0 means it shares nothing and any other total is a GEDmatch matrix cell. A
pair with no row has not been compared yet.
"""
import csv
import io

X = 23

MATCH_COLUMNS = ("ged_id", "site", "first_name", "surname", "suffix", "wikitree_id", "result",
                 "total_cm", "longest_cm", "segments", "x_cm", "checked")
SEGMENT_COLUMNS = ("chromosome", "start_pos", "end_pos", "cm", "snps")


def merge_overlaps(segs: list[list]) -> list[list]:
    """[[chr, start, end, cM, snps], ...] with overlapping reports of one segment merged:
    the span covers both, and the larger cM and SNP counts are kept."""
    out = []
    for s in sorted(segs, key=lambda x: (x[0], x[1], x[2])):
        c, start, end, cm, snps = s[0], s[1], s[2], float(s[3]), s[4]
        cur = out[-1] if out else None
        if cur and cur[0] == c and start <= cur[2]:
            cur[2] = max(cur[2], end)
            cur[3] = max(cur[3], cm)
            cur[4] = max((x for x in (cur[4], snps) if x is not None), default=None)
        else:
            out.append([c, start, end, cm, snps])
    return out


def summary(m: dict) -> dict:
    """result, total_cm, longest_cm, segments, x_cm for one stored comparison."""
    segs = merge_overlaps(m["segs"])
    if not segs and not float(m["total_cm"]):
        return {"result": "no match", "total_cm": 0, "longest_cm": "", "segments": 0, "x_cm": ""}
    auto = [s for s in segs if s[0] != X]
    xs = [s for s in segs if s[0] == X]
    if segs:
        return {"result": "segments", "total_cm": round(sum(s[3] for s in auto), 1),
                "longest_cm": round(max((s[3] for s in auto), default=0), 1), "segments": len(auto),
                "x_cm": round(sum(s[3] for s in xs), 1) if xs else ""}
    return {"result": "matrix total", "total_cm": m["total_cm"], "longest_cm": "", "segments": "",
            "x_cm": ""}


def _csv(columns, rows) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(columns)
    for r in rows:
        w.writerow(["" if r.get(c) is None else r[c] for c in columns])
    return buf.getvalue()


def matches_csv(rows: list[dict]) -> str:
    return _csv(MATCH_COLUMNS, rows)


def segments_csv(segs: list[list]) -> str:
    return _csv(SEGMENT_COLUMNS, [dict(zip(SEGMENT_COLUMNS, s)) for s in segs])


def plan_runs(kits: list[str], settled: set[tuple[str, str]]) -> tuple[list[str], list[tuple[str, int]]]:
    """Plan GEDmatch Multiple Kit Analysis runs that cover every unsettled pair of `kits`.

    That tool compares the first kit in the list against every other kit in it, so a run with
    kit K first settles every missing pair involving K. Runs are picked greedily: each time,
    the kit in the most still-missing pairs goes first (ties by kit number).

    settled: pairs (kit1 < kit2) that need no comparison. Returns (kits to enter: only those
    in some missing pair, the run kits first in run order; [(first kit, pairs it settles)])."""
    kits = sorted(set(kits))
    missing = {(a, b) for i, a in enumerate(kits) for b in kits[i + 1:] if (a, b) not in settled}
    involved = {k for pr in missing for k in pr}
    runs = []
    while missing:
        count: dict[str, int] = {}
        for a, b in missing:
            count[a] = count.get(a, 0) + 1
            count[b] = count.get(b, 0) + 1
        first = min(count, key=lambda k: (-count[k], k))
        runs.append((first, count[first]))
        missing = {pr for pr in missing if first not in pr}
    firsts = [k for k, _ in runs]
    return firsts + sorted(involved - set(firsts)), runs


def plan_downloads(mine: list[str], others: list[str],
                   settled: set[tuple[str, str]]) -> list[tuple[str, list[str]]]:
    """Which of your own kits each other kit still needs comparing with, for a site where a
    comparison is one pair at a time (MyHeritage: one match page, one download).

    mine: your own kits (managed), in the order to work through them; others: everyone else's.
    settled: pairs (kit1 < kit2) that need no comparison. One of your kits is skipped for a
    tester who is the same person (their kit is in `mine` too)."""
    out = []
    for k in others:
        todo = [m for m in mine if m != k and tuple(sorted((m, k))) not in settled]
        if todo:
            out.append((k, todo))
    return out


# ---- the chromosome painter: one kit against a set of others ---------------------------------

PAINT_COLUMNS = ("ged_id", "kit_id", "first_name", "surname", "suffix", "wikitree_id", "result",
                 "chromosome", "start_pos", "end_pos", "cm", "snps", "site", "base_kit")


def parse_chromosomes(s: str | None) -> set[int] | None:
    """'1,7,X' -> {1, 7, 23}; None for blank (every chromosome). ValueError on anything else."""
    out = set()
    for part in (s or "").replace(";", ",").replace(" ", ",").split(","):
        p = part.strip().upper()
        if not p:
            continue
        n = X if p in ("X", "23") else int(p) if p.isdigit() else 0
        if not 1 <= n <= X:
            raise ValueError(part)
        out.add(n)
    return out or None


def paint(bases: list, others: list, matches: dict[tuple[str, str], dict],
          chromosomes: set[int] | None, min_cm: float) -> list[dict]:
    """Rows for painting `bases` (KitRecords: one kit, or every kit of one person) against
    `others`: one row per merged segment of `min_cm` or more on `chromosomes`, and one row
    with blank positions for each other tester that has nothing to paint, its `result`
    saying why.

    matches: {(base ref, other ref): stored comparison} (kit_matches). The sites are treated
    as one store: kits placed on one person are one tester, and of all the pairs between a
    base kit and a tester's kits (each on one site), only the pair with the most painted
    segments is painted (then the most cM). The tester's other kits get the result `same
    person as <kit>`; the base's own person is left out. Each painted row names the pair's
    `site` and `base_kit`. cM are the chosen pair's own, never summed across sites."""
    from .kits import kit_label, kit_ref, testers

    def pairs(k):
        return [(b, matches[(kit_ref(b), kit_ref(k))]) for b in bases
                if b.site == k.site and (kit_ref(b), kit_ref(k)) in matches]

    def painted(m):
        return [s for s in merge_overlaps(m["segs"])
                if s[3] >= min_cm and (chromosomes is None or s[0] in chromosomes)]

    sites = sorted({b.site for b in bases if b.site})

    def why(k):
        if k.site not in sites:
            return f"not on {' or '.join(sites) or 'the same site'}"
        ms = [m for _, m in pairs(k)]
        if not ms:
            return "not compared"
        if any(m["segs"] for m in ms):
            return "nothing at this cM or on these chromosomes"
        return "matrix total" if any(float(m["total_cm"]) for m in ms) else "no match"

    def head(k):
        return {"ged_id": k.ged_id, "kit_id": k.kit_id, "first_name": k.first_name,
                "surname": k.surname, "suffix": k.suffix, "wikitree_id": k.wikitree_id}

    base_ids = {b.kit_id for b in bases}
    me = {b.wikitree_id.lower() for b in bases if b.wikitree_id}
    others = [k for k in others if k.kit_id not in base_ids
              and not (k.wikitree_id and k.wikitree_id.lower() in me)]
    shown, blank, dupes = [], [], []
    for tester in testers(others):
        options = [(b, k, painted(m)) for k in tester for b, m in pairs(k)]
        if options:
            b, best, segs = max(options, key=lambda o: (len(o[2]), sum(s[3] for s in o[2]),
                                                        bool(o[1].ged_id), -o[1].kit_id))
        else:
            b, best, segs = None, max(tester, key=lambda k: (k.site in sites, bool(k.ged_id),
                                                              -k.kit_id)), []
        for k in tester:
            if k is not best:
                dupes.append(head(k) | {"result": f"same person as {kit_label(head(best))}"})
        if segs:
            shown.append((b, best, segs))
        else:
            blank.append(head(best) | {"result": why(best)})
    shown.sort(key=lambda t: (-sum(s[3] for s in t[2]), kit_ref(t[1])))
    rows = [head(k) | {"result": "segments", "chromosome": s[0], "start_pos": s[1],
                       "end_pos": s[2], "cm": s[3], "snps": s[4], "site": k.site,
                       "base_kit": kit_ref(b)}
            for b, k, segs in shown for s in segs]
    order = ["not compared", "matrix total", "nothing at this cM or on these chromosomes",
             "no match"]
    blank.sort(key=lambda r: (order.index(r["result"]) if r["result"] in order else len(order),
                              r["ged_id"] or "", r["kit_id"]))
    return rows + blank + sorted(dupes, key=lambda r: (r["ged_id"] or "", r["kit_id"]))


def paint_csv(rows: list[dict]) -> str:
    return _csv(PAINT_COLUMNS, rows)
