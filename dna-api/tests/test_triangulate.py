"""Triangulated segments: the grouping, the attribution to a line, and the endpoint.

The fixture tree (conftest) is:

    Ancestor-1 -- Parent-1 -- Tester-1 (A100001) -- Tester-3 (C300003)
               |           \\- Indb-4  (E500005)
               \\- Two-0001 -- Tester-2 (B200002)

    Parent-2 (Tester-1's mother, no parents in the WikiTree data)
    GX7000007 is a kit on nobody.
"""
from dna_api import triangulate
from dna_api.catalog import Catalog


def catalog(*links) -> Catalog:
    cat = Catalog({})
    for child, *parents in links:
        cat.link(child, list(parents))
    return cat


def by_chrom(*pairs):
    """pair_segments' shape from (kitA, kitB, start, end, cM) tuples, all on chromosome 1."""
    out: dict = {1: {}}
    for a, b, start, end, cm in pairs:
        out[1].setdefault((a, b), []).append([start, end, cm])
    return out


# ---- grouping ----------------------------------------------------------------------------

def test_a_group_needs_every_pair():
    """Two kits both matching a third is not triangulation: B and C must match each other."""
    open_trio = by_chrom(("A", "B", 1_000_000, 40_000_000, 20.0),
                         ("A", "C", 1_000_000, 40_000_000, 20.0))
    assert triangulate.groups(open_trio, 5_000_000, 3) == []

    closed = by_chrom(*open_trio[1].items() and
                      [("A", "B", 1_000_000, 40_000_000, 20.0),
                       ("A", "C", 1_000_000, 40_000_000, 20.0),
                       ("B", "C", 1_000_000, 40_000_000, 20.0)])
    found = triangulate.groups(closed, 5_000_000, 3)
    assert [(g["kits"], g["start_pos"], g["end_pos"]) for g in found] == \
           [(["A", "B", "C"], 1_000_000, 40_000_000)]


def test_span_is_the_intersection_and_cm_the_weakest_pair():
    found = triangulate.groups(by_chrom(("A", "B", 1_000_000, 40_000_000, 20.0),
                                        ("A", "C", 5_000_000, 50_000_000, 25.0),
                                        ("B", "C", 2_000_000, 30_000_000, 9.5)), 5_000_000, 3)
    assert len(found) == 1
    g = found[0]
    assert (g["start_pos"], g["end_pos"]) == (5_000_000, 30_000_000)
    assert g["min_pair_cm"] == 9.5


def test_short_intersections_are_dropped():
    pairs = by_chrom(("A", "B", 1_000_000, 40_000_000, 20.0),
                     ("A", "C", 1_000_000, 40_000_000, 20.0),
                     ("B", "C", 38_000_000, 60_000_000, 20.0))     # overlap only 2 Mb
    assert triangulate.groups(pairs, 5_000_000, 3) == []
    assert len(triangulate.groups(pairs, 1_000_000, 3)) == 1


def test_the_x_and_small_segments_are_left_out():
    matches = {("A", "B"): {"total_cm": 30, "segs": [[1, 1_000_000, 40_000_000, 20.0],
                                                     [1, 50_000_000, 60_000_000, 3.0],
                                                     [23, 1_000_000, 40_000_000, 20.0]]}}
    assert triangulate.pair_segments(matches, 7) == {1: {("A", "B"): [[1_000_000, 40_000_000, 20.0]]}}


def test_duplicate_reports_of_one_segment_are_merged():
    matches = {("A", "B"): {"total_cm": 20, "segs": [[1, 1_000_000, 30_000_000, 18.0],
                                                     [1, 2_000_000, 40_000_000, 20.0]]}}
    assert triangulate.pair_segments(matches, 7) == {1: {("A", "B"): [[1_000_000, 40_000_000, 20.0]]}}


def test_a_four_member_group_beats_its_own_subsets():
    """With all six pairs matching over one span, the trios inside it are not reported too."""
    kits = ["A", "B", "C", "D"]
    pairs = by_chrom(*[(a, b, 1_000_000, 40_000_000, 20.0)
                       for i, a in enumerate(kits) for b in kits[i + 1:]])
    found = triangulate.groups(pairs, 5_000_000, 3)
    assert [g["kits"] for g in found] == [kits]


# ---- collapsing near-duplicate regions ---------------------------------------------------

def test_collapse_keeps_the_best_supported_variant():
    wide = {"line": "Anc-1", "chromosome": 1, "start_pos": 1_000_000, "end_pos": 40_000_000,
            "min_pair_cm": 8.0, "kits": ["A", "B", "C"]}
    narrow = {"line": "Anc-1", "chromosome": 1, "start_pos": 5_000_000, "end_pos": 30_000_000,
              "min_pair_cm": 9.0, "kits": ["A", "B", "C", "D"]}
    out = triangulate.collapse([wide, narrow])
    assert len(out) == 1
    assert out[0]["kits"] == ["A", "B", "C", "D"]          # more members wins
    assert out[0]["variants"] == 1
    assert out[0]["max_mb"] == 39.0                        # the wider span is still reported


def test_collapse_leaves_separate_regions_alone():
    a = {"line": "Anc-1", "chromosome": 1, "start_pos": 1_000_000, "end_pos": 10_000_000,
         "min_pair_cm": 8.0, "kits": ["A", "B", "C"]}
    b = dict(a, start_pos=80_000_000, end_pos=95_000_000)
    c = dict(a, chromosome=2)
    d = dict(a, line="Anc-2")
    assert len(triangulate.collapse([a, b, c, d])) == 4


# ---- attribution -------------------------------------------------------------------------

FIXTURE = catalog(("Tester-1", "Parent-1", "Parent-2"), ("Parent-1", "Ancestor-1"),
                  ("Indb-4", "Parent-1"), ("Two-0001", "Ancestor-1"),
                  ("Tester-2", "Two-0001"), ("Tester-3", "Tester-1"))
KIDS = triangulate.children_map(FIXTURE.parents)


def attribute(kits, placed, cat=FIXTURE, kids=KIDS):
    group = {"chromosome": 1, "start_pos": 1, "end_pos": 2, "min_pair_cm": 8.0, "kits": kits}
    return triangulate.attribute(group, placed, cat, kids)


def test_one_shared_ancestor_pins_to_a_person():
    g = attribute(["A100001", "B200002", "E500005"],
                  {"A100001": "Tester-1", "B200002": "Tester-2", "E500005": "Indb-4"})
    assert (g["line"], g["pin"], g["gens"]) == ("Ancestor-1", "person", 2)
    assert g["lines"] == 2                       # through Parent-1 and through Two-0001


def test_the_nearest_shared_ancestor_wins():
    """Tester-1, her son and her half-sister share Parent-1, who is below Ancestor-1."""
    g = attribute(["A100001", "C300003", "E500005"],
                  {"A100001": "Tester-1", "C300003": "Tester-3", "E500005": "Indb-4"})
    assert (g["line"], g["pin"], g["gens"]) == ("Parent-1", "person", 1)


def test_a_couple_cannot_be_split():
    cat = catalog(("Kid-1", "Dad-1", "Mum-1"), ("Kid-2", "Dad-1", "Mum-1"),
                  ("Kid-3", "Dad-1", "Mum-1"))
    g = attribute(["A", "B", "C"], {"A": "Kid-1", "B": "Kid-2", "C": "Kid-3"},
                  cat, triangulate.children_map(cat.parents))
    assert (g["line"], g["pin"]) == ("Dad-1+Mum-1", "couple")


def test_unrelated_candidates_are_ambiguous():
    """Endogamy: two unrelated couples married into each other, and the testers descend from
    all four through different children, so no one couple accounts for the segment."""
    cat = catalog(("Kid-1", "Dad-1", "Mum-1"), ("Kid-2", "Dad-1", "Mum-1"),
                  ("Kid-3", "Dad-2", "Mum-2"), ("Kid-4", "Dad-2", "Mum-2"),
                  ("Tester-A", "Kid-1", "Kid-3"), ("Tester-B", "Kid-2", "Kid-4"),
                  ("Tester-C", "Kid-1", "Kid-4"))
    g = attribute(["A", "B", "C"], {"A": "Tester-A", "B": "Tester-B", "C": "Tester-C"},
                  cat, triangulate.children_map(cat.parents))
    assert g["pin"] == "ambiguous"
    assert g["line"] == "Dad-1+Dad-2+Mum-1+Mum-2"


def test_two_candidates_who_are_not_spouses_are_ambiguous_too():
    """Both of these are shared by everyone and neither descends from the other, but they
    never had a child together, so calling them a couple would be wrong."""
    cat = catalog(*[(f"X{i}", "Head-1") for i in (1, 2, 3)],
                  *[(f"Y{i}", "Head-2") for i in (1, 2, 3)],
                  *[(f"Tester-{n}", f"X{i}", f"Y{i}") for i, n in enumerate("ABC", 1)])
    g = attribute(["A", "B", "C"], {"A": "Tester-A", "B": "Tester-B", "C": "Tester-C"},
                  cat, triangulate.children_map(cat.parents))
    assert (g["line"], g["pin"]) == ("Head-1+Head-2", "ambiguous")
    assert g["lines"] == 6                           # three children of each


def test_members_through_one_child_are_one_line_of_evidence():
    """Three testers, but two of them are siblings: Head-1 has only two children carrying it."""
    cat = catalog(("Sib-1", "Head-1"), ("Sib-2", "Head-1"), ("Kid-1", "Sib-1"), ("Kid-2", "Sib-1"),
                  ("Kid-3", "Sib-2"))
    kids = triangulate.children_map(cat.parents)
    g = attribute(["A", "B", "C"], {"A": "Kid-1", "B": "Kid-2", "C": "Kid-3"}, cat, kids)
    assert (g["line"], g["gens"], g["lines"]) == ("Head-1", 2)[:2] + (2,)
    assert len(g["kits"]) == 3                       # three kits, two lines
    assert triangulate._independent(["Kid-1", "Kid-2"], ["head-1"], cat, kids) == 1


def test_a_group_of_unplaced_kits_gets_no_line():
    g = attribute(["GX7000007", "A100001"], {"A100001": "Tester-1"})
    assert (g["line"], g["pin"], g["lines"]) == ("", "unplaced", "")


# ---- one member per tester ---------------------------------------------------------------

def test_a_testers_kits_merge_and_keep_the_best_comparison():
    m = lambda total, segs=(): {"total_cm": total, "segs": list(segs)}
    matches = {("A", "B"): m(0.0),                         # A compared with B: nothing shared
               ("B", "Y"): m(20.0, [[1, 1, 9, 20.0]]),     # Y, A's second upload, shares 20
               ("A", "Y"): m(3500.0, [[1, 1, 9, 280.0]]),  # the uploads with each other
               ("A", "C"): m(30.0, [[1, 1, 9, 30.0]]),
               ("C", "Y"): m(10.0, [[1, 1, 9, 10.0]])}
    out = triangulate.by_tester(matches, [["A", "Y"], ["B"], ["C"]])
    assert set(out) == {("A=Y", "B"), ("A=Y", "C")}
    assert out[("A=Y", "B")]["total_cm"] == 20.0       # segment detail beats a 0
    assert out[("A=Y", "C")]["total_cm"] == 30.0       # then the larger total


# ---- the endpoint ------------------------------------------------------------------------

def triangulating(tree, kits, start=1_000_000, end=40_000_000, cm=20.0, chrom=1):
    """Give every pair of these kits a segment over the same span, so they triangulate."""
    for i, a in enumerate(sorted(kits)):
        for b in sorted(kits)[i + 1:]:
            m = tree.matches.setdefault((a, b), {"total_cm": 0.0, "segs": []})
            m["segs"].append([chrom, start, end, cm])
            m["total_cm"] += cm


def test_endpoint_reports_the_group_and_its_line(client, tree):
    triangulating(tree, ["A100001", "B200002", "E500005"])
    r = client.get("/segments/triangulated", params={"tag": "Paternal"})
    assert r.status_code == 200
    header, row = r.text.splitlines()
    assert header == ("line,pin,gens,chromosome,start_pos,end_pos,mb,max_mb,min_pair_cm,"
                      "members,lines,variants,kits")
    assert row == "Ancestor-1,person,2,1,1000000,40000000,39.0,39.0,20.0,3,2,0,A100001;B200002;E500005"


def test_endpoint_summarises_by_line(client, tree):
    triangulating(tree, ["A100001", "B200002", "E500005"])
    triangulating(tree, ["A100001", "B200002", "E500005"], 60_000_000, 80_000_000, 15.0, chrom=2)
    r = client.get("/segments/triangulated", params={"tag": "Paternal", "summary": "true"})
    header, row = r.text.splitlines()
    assert header == "line,pin,gens,lines,groups,total_mb,longest_mb,kits"
    assert row == "Ancestor-1,person,2,2,2,59.0,39.0,A100001;B200002;E500005"


def test_endpoint_skips_recent_lines_on_request(client, tree):
    triangulating(tree, ["A100001", "C300003", "E500005"])         # pins to Parent-1, gens 1
    assert len(client.get("/segments/triangulated",
                          params={"tag": "Paternal"}).text.splitlines()) == 2
    assert client.get("/segments/triangulated",
                      params={"tag": "Paternal", "min_gens": 2}).text.strip().count("\n") == 0


def test_endpoint_keeps_an_unplaced_member_in_the_group(client, tree):
    triangulating(tree, ["A100001", "B200002", "GX7000007"])
    row = client.get("/segments/triangulated", params={"tag": "Paternal"}).text.splitlines()[1]
    assert row.startswith("Ancestor-1,person,2,")
    assert row.endswith("A100001;B200002;GX7000007")


def test_endpoint_narrows_to_one_ancestors_descendants(client, tree):
    triangulating(tree, ["A100001", "C300003", "E500005"])
    kept = client.get("/segments/triangulated",
                      params={"tag": "Paternal", "descendant_of": "Parent-1"})
    assert len(kept.text.splitlines()) == 2        # all three descend from Parent-1
    narrow = client.get("/segments/triangulated",
                        params={"tag": "Paternal", "descendant_of": "Two-0001"})
    assert narrow.status_code == 404               # only Tester-2 does
    assert "1 kit(s) of 1 tester(s) match" in narrow.json()["detail"]


def test_endpoint_counts_kits_on_one_person_once(client, tree):
    client.post("/kits", params={"ged_id": "AB1000002", "wikitree_id": "Tester-1", "tags": "Paternal"})
    triangulating(tree, ["A100001", "B200002", "AB1000002"])
    assert client.get("/segments/triangulated", params={"tag": "Paternal"}).text.splitlines()[1:] == []


def test_endpoint_rejects_an_unknown_person(client):
    r = client.get("/segments/triangulated", params={"descendant_of": "Nobody-9999"})
    assert r.status_code == 404
    assert r.json()["title"] == "Person not found"
