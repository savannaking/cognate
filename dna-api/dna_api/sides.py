"""Which of a tester's two copies each shared segment sits on, worked out from what the
matches share with *each other*.

A tester has two copies of every chromosome, one from each parent. Two matches who both
share a stretch of one chromosome with the tester are either on the same copy or on opposite
ones, and their own comparison with each other says which:

  same        they share that same stretch with each other as well. Three people over one
              piece of DNA is a triangulated group, so it came down one line and the two are
              on the same copy of the tester's chromosome.

  opposite    they were compared and share nothing over that stretch. Two people who both
              have the tester's DNA there and do not have each other's cannot be on the same
              copy. This is the evidence this module was written for: a comparison that came
              back empty is usually filed away and forgotten, and it is the stronger of the
              two.

Each statement is about a pair, and chaining them sorts whole clusters of matches onto one
copy or the other: parity union-find, the same machinery as two-colouring a graph. Only the
pairs disagree with each other, never the chain, so a chain can be followed as far as the
comparisons go. A cluster is then anchored by any member whose side is already known (a
tested parent carries the segment, or the walk up the tree put it on an ancestor above one
parent), and the anchor names both copies at once: the rest of that cluster is that parent,
and everything at the other parity is the other parent.

Three things the arithmetic has to respect:

  the threshold   "no match" only means "nothing above the site's floor", about 7 cM at
                  GEDmatch and 8 at MyHeritage. Two matches overlapping on the tester for
                  4 cM may well share that 4 cM and have no row to show for it, so an
                  overlap under the floor says nothing and no constraint is made. The
                  overlap's size is estimated from each segment's own cM per base, the
                  smaller estimate taken.

                  The floor used is 10 cM rather than either site's own, because a stretch
                  that only just clears a site's threshold is where its reading is least
                  dependable: the endpoints are approximate, the estimate of the overlap is
                  pro rata, and a few cM of slack in either reading decides whether anything
                  was reported. In practice the sides read off 8 cM overlaps were
                  the doubtful ones, which is what set it there.

  endogamy        a positive match between two matches in an endogamous population is cheap: they are
                  very likely related to each other as well, on a line that has nothing to do
                  with the tester, and over the same stretch by chance in families this tangled. A
                  no-match cannot happen that way. So the opposite constraints are applied
                  first and a same constraint is only applied where it does not contradict
                  one. Where a segment's link to its anchor leans on a same constraint, it
                  comes out provisional.

  contradictions  a cycle of constraints that comes out odd cannot be satisfied by two
                  copies. Something in it is wrong: a segment that is identical by state, two
                  readings merged into one row, a match whose kit is a mix of people. Those
                  are recorded rather than resolved, since they are a good way of finding bad
                  segments.

A whole chromosome is solved at once, not stretch by stretch. A copy does not change hands
along a chromosome: the paternal copy is paternal end to end, and crossovers happened in the
parent's meiosis, inside what they passed on. So one anchor anywhere on a chromosome labels
every cluster that reaches it. The node is one shared segment rather than one match, so a
match related to the tester on both sides has their two segments sorted separately instead of
being forced onto one copy.
"""

SEGMENT_COLUMNS = ("chromosome", "start_pos", "end_pos", "cm", "match", "name", "kit", "site",
                   "cluster", "side", "side_name", "strength", "firm_links", "soft_links")
CONFLICT_COLUMNS = ("chromosome", "start_pos", "end_pos", "overlap_cm", "match_a", "name_a",
                    "match_b", "name_b", "says", "against")
EVIDENCE_COLUMNS = ("chromosome", "start_pos", "end_pos", "overlap_cm", "match_a", "name_a",
                    "a_cm", "cluster_a", "match_b", "name_b", "b_cm", "cluster_b", "says",
                    "applied")

SAME, OPPOSITE = 0, 1


class Parity:
    """Union-find where every node also carries whether it is on the same side as its root or
    the other one, and whether the chain that put it there leans on a same-side constraint."""

    def __init__(self):
        self.up: dict = {}
        self.par: dict = {}      # parity to the parent link
        self.soft: dict = {}     # whether the parent link rests on a same-side constraint
        self.size: dict = {}

    def add(self, x) -> None:
        if x not in self.up:
            self.up[x], self.par[x], self.soft[x], self.size[x] = x, 0, False, 1

    def find(self, x) -> tuple:
        """(root, parity to the root, whether any link on the way is a soft one)."""
        self.add(x)
        path = []
        node = x
        while self.up[node] != node:
            path.append(node)
            node = self.up[node]
        root = node
        par, soft = 0, False
        for one in reversed(path):               # nearest the root first
            par ^= self.par[one]
            soft = soft or self.soft[one]
            self.up[one], self.par[one], self.soft[one] = root, par, soft
        return root, par, soft

    def union(self, a, b, parity: int, soft: bool) -> bool:
        """Join a and b, `parity` being SAME or OPPOSITE. False when the two are already
        placed and this says otherwise, in which case nothing is changed."""
        ra, pa, sa = self.find(a)
        rb, pb, sb = self.find(b)
        if ra == rb:
            return (pa ^ pb) == parity
        if self.size[ra] < self.size[rb]:
            ra, rb, pa, pb, sa, sb = rb, ra, pb, pa, sb, sa
        self.up[rb] = ra
        self.par[rb] = pa ^ pb ^ parity
        self.soft[rb] = soft or sa or sb
        self.size[ra] += self.size[rb]
        return True


def density(seg: dict) -> float:
    """cM per base in a segment, for reading a part of it off."""
    span = max(int(seg["end_pos"]) - int(seg["start_pos"]), 1)
    return float(seg["cm"]) / span


def overlap_cm(a: dict, b: dict) -> tuple[int, int, float]:
    """Where two segments overlap and how long it is in cM: (start, end, cm), the smaller of
    the two segments' own readings of the stretch, which is the one a comparison between the
    two matches would have had to clear. (0, 0, 0.0) when they do not overlap."""
    lo = max(int(a["start_pos"]), int(b["start_pos"]))
    hi = min(int(a["end_pos"]), int(b["end_pos"]))
    if hi <= lo:
        return 0, 0, 0.0
    return lo, hi, min(density(a), density(b)) * (hi - lo)


def constraints(segments: list[dict], share, min_overlap: float) -> list[dict]:
    """Every statement the matches' own comparisons make about the tester's segments.

    `segments` are one tester's shared segments, each with match, chromosome, start_pos,
    end_pos, cm. `share(a, b, chrom, start, end)` answers whether those two matches share
    that stretch with each other: True, False when they were compared and do not, None when
    they were never compared.

    Each statement is {a, b (indexes into segments), says: SAME | OPPOSITE, chromosome,
    start_pos, end_pos, overlap_cm}. A pair that was not compared, that overlaps too little
    for a no-match to mean anything, or that is the same match twice makes none."""
    out = []
    by_chrom: dict[int, list[int]] = {}
    for i, seg in enumerate(segments):
        by_chrom.setdefault(int(seg["chromosome"]), []).append(i)
    for chrom, here in by_chrom.items():
        for n, i in enumerate(here):
            for j in here[n + 1:]:
                a, b = segments[i], segments[j]
                if a["match"] == b["match"]:
                    continue
                lo, hi, cm = overlap_cm(a, b)
                if hi <= lo:
                    continue
                answer = share(a["match"], b["match"], chrom, lo, hi)
                if answer is None:
                    continue                      # never compared: nothing to say
                if answer is False and cm < min_overlap:
                    continue                      # too short for the comparison to have found
                out.append({"a": i, "b": j, "says": SAME if answer else OPPOSITE,
                            "chromosome": chrom, "start_pos": lo, "end_pos": hi,
                            "overlap_cm": round(cm, 1)})
    return out


def solve(segments: list[dict], rules: list[dict]) -> tuple[dict, list[dict]]:
    """Sort the segments onto two copies per chromosome.

    The opposite constraints go in first and the same ones only where they fit, because a
    positive match between two matches can be real and still be about a line that has nothing
    to do with the tester, while a no-match cannot be anything else.

    Returns ({segment index: {cluster, parity, soft, firm_links, soft_links}}, contradictions).
    `cluster` is the root segment's index, `parity` 0 or 1 is which of its two sides, and
    `soft` says the chain to the root leans on a same-side constraint somewhere.

    A contradiction is a constraint that the ones before it rule out: {constraint fields,
    against: 'opposite' | 'same'}, `against` being what was already settled."""
    sets = Parity()
    for i in range(len(segments)):
        sets.add(i)
    clashes = []
    for want in (OPPOSITE, SAME):
        for rule in rules:
            if rule["says"] != want:
                continue
            if not sets.union(rule["a"], rule["b"], rule["says"], rule["says"] == SAME):
                clashes.append(rule | {"against": "same" if want == OPPOSITE else "opposite"})
    firm: dict[int, int] = {}
    soft_links: dict[int, int] = {}
    settled = {(c["a"], c["b"]) for c in clashes}
    for rule in rules:
        if (rule["a"], rule["b"]) in settled:
            continue
        counts = soft_links if rule["says"] == SAME else firm
        for who in (rule["a"], rule["b"]):
            counts[who] = counts.get(who, 0) + 1
    placed = {}
    for i in range(len(segments)):
        root, par, soft = sets.find(i)
        placed[i] = {"cluster": root, "parity": par, "soft": soft,
                     "firm_links": firm.get(i, 0), "soft_links": soft_links.get(i, 0)}
    return placed, clashes


def label(segments: list[dict], placed: dict, anchors: dict[int, str],
          pair: list[str]) -> tuple[dict, list[dict]]:
    """Give each cluster a side, where something in it is already known.

    `anchors` maps a segment index to the parent of the tester it is known to have come
    through; `pair` is the tester's two parents. One anchor settles the whole cluster: its own
    parity is that parent, the other parity is the other parent.

    Returns ({segment index: {side, strength}}, disagreements). `strength` is 'firm' when
    nothing on the chain between the segment and the anchor rests on a same-side constraint,
    and 'soft' when something does. A cluster whose anchors disagree is left unlabelled and
    the anchors that fell out are reported as {a, b, says, against}, since there is no telling
    which of them is the wrong one: the tree put those two segments on sides the comparisons
    say they cannot be on."""
    if len(pair) != 2:
        return {}, []        # with one parent in the tree there is no other side to name
    others = {p: next((o for o in pair if o != p), "") for p in pair}
    mine = {i: who for i, who in anchors.items() if i in placed and who in others}
    by_cluster: dict[int, list[int]] = {}
    for i in mine:
        by_cluster.setdefault(placed[i]["cluster"], []).append(i)
    out, split = {}, []
    for cluster, anchored in by_cluster.items():
        # each anchor read as "the parent whose side parity 0 is", so they can be compared
        first = min(anchored)
        at_zero = mine[first] if placed[first]["parity"] == 0 else others[mine[first]]
        odd = [i for i in anchored
               if (mine[i] if placed[i]["parity"] == 0 else others[mine[i]]) != at_zero]
        if odd:
            split += [{"a": first, "b": i,
                       "says": "same" if mine[i] == mine[first] else "opposite",
                       "against": "opposite" if placed[i]["parity"] != placed[first]["parity"]
                                  else "same"}
                      for i in odd]
            continue
        firm_anchor = all(not placed[i]["soft"] for i in anchored)
        for i, p in placed.items():
            if p["cluster"] != cluster:
                continue
            out[i] = {"side": at_zero if p["parity"] == 0 else others[at_zero],
                      "strength": "soft" if p["soft"] or not firm_anchor else "firm"}
    return out, split


def cluster_names(segments: list[dict], placed: dict) -> dict[int, str]:
    """A short name for each (cluster, parity): '3a' and '3b' are the two copies of the piece
    of chromosome 3 one cluster covers, '3c' and '3d' the next cluster's, and so on. A cluster
    of one segment, which no comparison has anything to say about, gets no name."""
    by_chrom: dict[int, dict[int, list[int]]] = {}
    for i, p in placed.items():
        by_chrom.setdefault(int(segments[i]["chromosome"]), {}).setdefault(
            p["cluster"], []).append(i)
    out: dict[int, str] = {}
    for chrom, clusters in by_chrom.items():
        order = sorted(clusters.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        letter = 0
        for _, members in order:
            if len(members) < 2:
                continue
            for i in members:
                out[i] = f"{chrom}{_letters(letter + placed[i]['parity'])}"
            letter += 2
    return out


def _letters(n: int) -> str:
    """0 -> a, 25 -> z, 26 -> aa: enough names for any number of clusters."""
    out = ""
    while True:
        out = chr(ord("a") + n % 26) + out
        n = n // 26 - 1
        if n < 0:
            return out
