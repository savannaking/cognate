"""Reconstructed ancestors: which of a tester's shared segments can be said to have come
down through which ancestor.

A segment of DNA a tester shares with a match came down one line. Two kinds of evidence can
say which, and the walk up stops at the first ancestor neither can name:

  parent   a parent (or any ancestor already on the path) has tested. If they share the
           segment with the same match it came through them; if they were compared with that
           match and do not share it, it came through their spouse. No tree reasoning is
           involved, so endogamy cannot touch it. This is what reconstructs an untested
           grandmother from a tested grandfather.

  named    every line the tester and the match share in the whole tree passes through the
           same parent, so the segment came down that side. That is one line where the two
           are related once, and all forty where they are an endogamous tangle on one side
           of the family. The walk stops where the lines part, and where a line's head is a
           couple, since autosomal DNA cannot separate spouses.

  triangulated
           where those lines part, a third person who shares the same stretch with the tester
           *and* with the match, and who sits on only one of the lines, says which way it
           came. Requiring the two to share it with each other is what keeps the two copies
           of a chromosome apart, which matters most in exactly the endogamous families where
           this is useful.

  copy     a tested child of the tester says which of their two copies a segment sits on:
           the child has one of them at every locus, so a match who shares the stretch with
           the child too is on that copy and a match compared with the child who does not
           share it there is on the other. Where the walk has already put one segment at that
           locus on a parent, every other segment there follows from its copy, and a segment
           on the opposite copy came through the other parent. That is the only negative
           evidence here, and it needs no raw files: the match lists are enough.

Both stop where the evidence does. A segment that can only be narrowed to "one of this
couple" stays with the last ancestor that was certain, which is the honest answer: autosomal
DNA cannot separate spouses without a match who descends from one of them alone.

`lines` counts the children of an ancestor through whom the supporting matches descend: one
is a provisional assignment, two or more is a confirmed one, because two lines of descent
agreeing is a much stronger claim than one match's tree being right. Only matches who share
exactly one line with the tester are counted there: where several lines agree on a side the
step is sound, but it rests on the tree being complete, so it is never called confirmed on
its own.
"""
import csv
import io

SEGMENT_COLUMNS = ("ancestor", "chromosome", "start_pos", "end_pos", "cm", "method",
                   "confidence", "lines", "copy", "base_kit", "match_kit", "match_person",
                   "site")
SIDE_COLUMNS = ("chromosome", "start_pos", "end_pos", "side", "name", "copy", "reference",
                "segments", "cm", "conflict")
SUMMARY_COLUMNS = ("ancestor", "name", "gens", "segments", "cm", "confirmed", "provisional",
                   "built_at")
GAP_COLUMNS = ("match_a", "match_b", "kits_a", "kits_b", "forks", "at")


def overlapping(a: tuple[int, int], b: tuple[int, int], least: float = 0.5) -> bool:
    """Whether b covers at least `least` of a (same chromosome assumed)."""
    span = max(a[1] - a[0], 1)
    return (min(a[1], b[1]) - max(a[0], b[0])) >= least * span


class Carriage:
    """Who shares a given segment with a given match.

    `segments` maps (tester, match person) to the stretches they share, and `compared`
    holds the pairs of people whose kits were compared at all. Not sharing only means
    something when the two were compared; otherwise the answer is "not known".
    """

    def __init__(self, segments: dict, compared: set):
        self.segments, self.compared = segments, compared

    def carries(self, who: str, match: str, chrom: int, span: tuple[int, int]) -> bool | None:
        if not who:
            return None
        for c, start, end in self.segments.get((who, match), ()):
            if c == chrom and overlapping(span, (start, end)):
                return True
        return False if (who, match) in self.compared else None

    def share(self, who: str, match: str, chrom: int, span: tuple[int, int]) -> float | None:
        """How much of the stretch the two share, as a fraction of it: 0 when they were
        compared and share none of it, None when they were never compared. Between 0 and a
        half means they share part of it, which over a child's segment is a crossover inside
        the stretch rather than an answer about it."""
        if not who:
            return None
        best = 0.0
        for c, start, end in self.segments.get((who, match), ()):
            if c == chrom:
                covered = min(span[1], end) - max(span[0], start)
                best = max(best, covered / max(span[1] - span[0], 1))
        if best <= 0:
            return 0.0 if (who, match) in self.compared else None
        return best


def reaches(ancestors, who: str, head: str) -> bool:
    """Whether the line's head is this person or above them."""
    return bool(who) and (who == head or head in ancestors(who))


def through(parents: dict, who: str, lines: list[list[str]], ancestors) -> set[str]:
    """Which parents of `who` the shared lines lead through: one means the side is settled,
    two means they part here."""
    pair = sorted(parents.get(who, set()))
    return {p for heads in lines for h in heads for p in pair if reaches(ancestors, p, h)}


def path(base: str, match: str, chrom: int, span: tuple[int, int], parents: dict,
         carriage: Carriage, lines: list[list[str]], ancestors, max_gens: int,
         resolve=None) -> list[tuple[str, str, int | None]]:
    """The ancestors this segment passed through, nearest first, with the rule that named
    each: [(ancestor, 'parent' | 'named'), ...].

    `lines` is every line the tester and the match share, each as its head or couple. A step
    is taken when all of them pass through the same parent, whether that is one line or
    forty: a match related only through the tester's mother makes the segment hers,
    however many lines they share with her.

    Where the lines part, `resolve(current, candidates, chrom, span)` is asked to break the
    tie with a third person who shares this stretch with both of us and sits on only one of
    the candidate lines; it answers (parent, branches) or None. A line whose head is a couple
    reaches through one parent, so it is not a fork and nothing can break it: autosomal DNA
    cannot separate spouses.

    Each step comes back as (ancestor, method, branches), branches being None except where a
    tie was broken."""
    out: list[tuple[str, str, int | None]] = []
    current = base
    for _ in range(max_gens):
        pair = sorted(parents.get(current, set()))
        if not pair:
            break
        father, mother = (pair + ["", ""])[:2]
        branches = None
        carried = {p: carriage.carries(p, match, chrom, span) for p in (father, mother)}
        chosen = method = None
        for one, other in ((father, mother), (mother, father)):
            if carried.get(one) is True and carried.get(other) is not True:
                chosen, method = one, "parent"
                break
            # the segment is in `current`, so a tested parent who does not carry it rules
            # their side out and leaves the other
            if carried.get(one) is False and other:
                chosen, method = other, "parent"
                break
        if chosen is None and lines:
            towards = through(parents, current, lines, ancestors)
            if len(towards) == 1:
                chosen, method = towards.pop(), "named"
            elif len(towards) > 1 and resolve:
                answer = resolve(current, towards, chrom, span)
                if answer:
                    chosen, branches = answer
                    method = "triangulated"
        if chosen is None:
            break
        out.append((chosen, method, branches))
        current = chosen
    return out


def reference_child(parents: dict, base: str, tested: set[str], compared: set) -> str:
    """The child of the tester to measure the copies against: the one compared with most
    people, since every comparison they have is a segment that can be placed on a copy."""
    children = [c for c, ps in parents.items() if base in ps and c in tested]
    return max(children, key=lambda c: (sum(1 for pair in compared if pair[0] == c), c),
               default="")


def copy_of(carriage: Carriage, child: str, match: str, chrom: int, span: tuple[int, int],
            through_other_parent: bool) -> str:
    """Which of the tester's copies this segment sits on, named from the child's side.

    The child has one of the tester's two copies at every locus. A match who shares the
    stretch with the child as well is on that copy; a match who was compared with the child
    and does not share it there is on the other one.

    A match who is also related to the child's other parent could be sharing with the child
    through that parent, on the copy that did not come from the tester at all, which would
    read as 'transmitted' wrongly. So the caller says whether the match's lines to the child
    run through that other parent, and such a match is left unplaced. A match with no known
    relationship to either is taken as it comes: an undocumented line to the other parent is
    always possible, and in an endogamous family not unlikely, which is why a copy pins a
    side only through a confirmed assignment. Not sharing needs no guard at all: it is not
    sharing by any route.

    A long stretch can straddle a crossover in the child's own meiosis, so that they have
    part of it and not the rest. That says nothing about the stretch as a whole, so anything
    between nothing and half of it is left unplaced rather than read as the other copy."""
    share = carriage.share(child, match, chrom, span)
    if share is None:
        return ""
    if share >= 0.5:
        return "" if through_other_parent else "transmitted"
    return "untransmitted" if share == 0 else ""


def pins(rows: list[dict], parents: dict, base: str) -> list[dict]:
    """Stretches where a copy is known to be one parent's: a segment that the walk put on a
    parent and that sits on a known copy. Only confirmed assignments pin a side, so what is
    read off them afterwards is as good as they are."""
    pair = parents.get(base, set())
    return [r for r in rows if r.get("copy") and r["ancestor"] in pair
            and r.get("confidence") == "confirmed"]


def side_from_copy(pinned: list[dict], parents: dict, base: str, chrom: int,
                   span: tuple[int, int], copy: str) -> str:
    """Which parent a segment came through, read off the copy it sits on.

    A pin covering this stretch says which parent that copy is there; the same copy is the
    same parent, and the other copy is the other parent, which is the only piece of negative
    evidence in the walk. Pins that disagree about a stretch say nothing: a crossover between
    them, or a mistake, and there is no telling which."""
    if not copy:
        return ""
    pair = sorted(parents.get(base, set()))
    if len(pair) != 2:
        return ""                       # with one parent in the tree there is no other side
    answers = set()
    for p in pinned:
        if p["chromosome"] != chrom:
            continue
        if not overlapping(span, (p["start_pos"], p["end_pos"])):
            continue
        same = p["copy"] == copy
        answers.add(p["ancestor"] if same else next(o for o in pair if o != p["ancestor"]))
    return answers.pop() if len(answers) == 1 else ""


def children_through(parents: dict, ancestor: str, who: str, ancestors) -> set[str]:
    """Which children of this ancestor the person descends from (usually one)."""
    return {c for c, ps in parents.items() if ancestor in ps
            and (c == who or c in ancestors(who))}


def assignments(found: list[dict], parents: dict, ancestors) -> list[dict]:
    """Rows ready to store. `found` holds one entry per (segment, ancestor) step, each with
    ancestor, method, match, shared (the lines the tester and that match share), chromosome,
    start_pos, end_pos, segment_id and base_kit_id.

    A named assignment is confirmed when the matches putting that stretch there descend
    through two different children of the line they came down: two branches agreeing is a
    much stronger claim than one match's tree being right. Counting the branches rather than
    the matches keeps a group of siblings from looking like a group of cousins.

    The ancestors between the tester and a line's head are on the tester's side of the line,
    not the match's, so the branches are counted at the head either way."""
    out = []
    for row in found:
        if row["method"] == "parent":
            out.append(row | {"confidence": "confirmed", "lines": None})
            continue
        if row["method"] == "triangulated":
            # the people who broke the tie are the lines of descent behind this one
            branches = row.get("branches") or 0
            out.append(row | {"lines": branches,
                              "confidence": "confirmed" if branches > 1 else "provisional"})
            continue
        branches: set[tuple[str, str]] = set()
        for other in found:
            if (other["ancestor"] == row["ancestor"] and other["method"] == "named"
                    and other["chromosome"] == row["chromosome"]
                    and overlapping((row["start_pos"], row["end_pos"]),
                                    (other["start_pos"], other["end_pos"]))):
                shared = other.get("shared", ())
                if len(shared) != 1:
                    continue        # sound as a step, but it leans on the tree being whole
                for head in shared[0]:
                    branches |= {(head, c) for c in
                                 children_through(parents, head, other["match"], ancestors)}
        out.append(row | {"confidence": "confirmed" if len(branches) > 1 else "provisional",
                          "lines": len(branches)})
    return out


def merged_cm(rows: list[dict]) -> float:
    """Total cM of a set of segments, overlapping ones counted once: the longest reading of
    a stretch stands for it, as two matches over the same DNA are one piece of the ancestor."""
    total = 0.0
    by_chrom: dict[int, list[tuple[int, int, float]]] = {}
    for r in rows:
        by_chrom.setdefault(int(r["chromosome"]), []).append(
            (int(r["start_pos"]), int(r["end_pos"]), float(r["cm"])))
    for segs in by_chrom.values():
        cur_start = cur_end = None
        cur_cm = 0.0
        for start, end, cm in sorted(segs):
            if cur_end is not None and start <= cur_end:
                if end > cur_end:                       # a longer reading of the same stretch
                    cur_cm = max(cur_cm, cm)
                    cur_end = end
                else:
                    cur_cm = max(cur_cm, cm)
            else:
                total += cur_cm
                cur_start, cur_end, cur_cm = start, end, cm
        total += cur_cm
    return round(total, 1)


def csv_text(columns, rows_) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(columns)
    for r in rows_:
        w.writerow(["" if r.get(c) is None else r[c] for c in columns])
    return buf.getvalue()


def side_spans(rows: list[dict], parents: dict, base: str) -> list[dict]:
    """The tester's chromosomes labelled by side: one span per run of segments on the same
    copy from the same parent, overlapping ones merged.

    Where a parent's segments switch copy along a chromosome, that switch is a crossover in
    the meiosis that made the reference child, so the two labels sit side by side rather than
    contradicting each other."""
    pair = parents.get(base.lower(), set())
    wanted = [r for r in rows if r.get("copy") and r["ancestor"].lower() in pair]
    out: list[dict] = []
    by_key: dict[tuple, list] = {}
    for r in wanted:
        by_key.setdefault((int(r["chromosome"]), r["ancestor"], r["copy"]), []).append(r)
    for (chrom, ancestor, copy), segs in by_key.items():
        segs.sort(key=lambda r: int(r["start_pos"]))
        run: list[dict] = []
        for seg in segs:
            if run and int(seg["start_pos"]) <= max(int(s["end_pos"]) for s in run):
                run.append(seg)
                continue
            if run:
                out.append(_span(chrom, ancestor, copy, run))
            run = [seg]
        if run:
            out.append(_span(chrom, ancestor, copy, run))
    for a in out:
        a["conflict"] = ""
    for a in out:
        for b in out:
            if a is b or a["chromosome"] != b["chromosome"]:
                continue
            if b["end_pos"] <= a["start_pos"] or b["start_pos"] >= a["end_pos"]:
                continue
            # one copy is one parent's: the same copy cannot be two parents, and one
            # parent cannot be on both copies at the same place
            if (a["copy"] == b["copy"]) != (a["side"] == b["side"]):
                a["conflict"] = b["side"] if a["copy"] == b["copy"] else "both copies"
    return sorted(out, key=lambda r: (r["chromosome"], r["start_pos"]))


def _span(chrom: int, ancestor: str, copy: str, run: list[dict]) -> dict:
    return {"chromosome": chrom, "start_pos": min(int(s["start_pos"]) for s in run),
            "end_pos": max(int(s["end_pos"]) for s in run), "side": ancestor, "copy": copy,
            "reference": next((s.get("reference_kit") for s in run if s.get("reference_kit")), ""),
            "segments": len(run), "cm": merged_cm(run)}
