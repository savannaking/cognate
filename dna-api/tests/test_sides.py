"""Sorting a tester's segments onto their two copies of a chromosome, from what the matches
share with each other and, more often, do not.

The case this was written for: two of a tester's matches both paint a stretch of chromosome 3, which
looks like they are on the same side until you remember that the two of them were compared
and share nothing at all. They cannot both be on the copy that came from the same parent, so
whichever one has a side already names the other's.
"""
import csv
import io

import pytest
from fastapi.testclient import TestClient

from dna_api import sides
from dna_api.app import create_app
from conftest import FakeTree, settings
from test_reconstruct import kit_for, share

SEG = [1, 1_000_000, 20_000_000, 30.0]
OVER = [1, 5_000_000, 25_000_000, 30.0]           # overlaps SEG by 15 Mb
APART = [1, 60_000_000, 80_000_000, 30.0]         # nowhere near either
NARROW = [1, 15_000_000, 34_000_000, 30.0]        # overlaps SEG by 5 Mb, about 8 cM


@pytest.fixture
def tree():
    return FakeTree()


@pytest.fixture
def client(tree):
    return TestClient(create_app(settings(), tree), base_url="http://localhost")


def rows(response):
    assert response.status_code == 200, response.text
    return list(csv.DictReader(io.StringIO(response.text)))


def seg(match, chrom, start, end, cm, segment_id=0):
    return {"match": match, "chromosome": chrom, "start_pos": start, "end_pos": end, "cm": cm,
            "segment_id": segment_id}


def always(answer):
    return lambda *_: answer


# ---- the solver on its own -----------------------------------------------------------------

def test_a_no_match_puts_two_overlapping_segments_on_opposite_copies():
    segs = [seg("a", 3, 100, 200, 20.0), seg("b", 3, 150, 250, 20.0)]
    rules = sides.constraints(segs, always(False), 7)
    assert [r["says"] for r in rules] == [sides.OPPOSITE]
    placed, clashes = sides.solve(segs, rules)
    assert clashes == []
    assert placed[0]["cluster"] == placed[1]["cluster"]
    assert placed[0]["parity"] != placed[1]["parity"]


def test_a_shared_stretch_puts_them_on_the_same_copy():
    segs = [seg("a", 3, 100, 200, 20.0), seg("b", 3, 150, 250, 20.0)]
    placed, _ = sides.solve(segs, sides.constraints(segs, always(True), 7))
    assert placed[0]["parity"] == placed[1]["parity"]
    assert placed[0]["soft"] or placed[1]["soft"]      # one of them leans on the match


def test_an_overlap_too_short_to_have_been_found_says_nothing():
    """A no-match only means "nothing above the site's floor"; 1 Mb of a 20 cM segment is
    about 1 cM, so the two could share it and have no row to show for it."""
    segs = [seg("a", 3, 100_000_000, 120_000_000, 20.0),
            seg("b", 3, 119_000_000, 140_000_000, 20.0)]
    assert sides.constraints(segs, always(False), 7) == []
    assert len(sides.constraints(segs, always(True), 7)) == 1    # a match still counts


def test_segments_on_different_chromosomes_make_no_statement():
    segs = [seg("a", 3, 100, 200, 20.0), seg("b", 4, 100, 200, 20.0)]
    assert sides.constraints(segs, always(False), 7) == []


def test_two_segments_of_one_match_are_not_compared_with_themselves():
    segs = [seg("a", 3, 100, 200, 20.0), seg("a", 3, 150, 250, 20.0)]
    assert sides.constraints(segs, always(False), 7) == []


def test_a_pair_that_was_never_compared_makes_no_statement():
    segs = [seg("a", 3, 100, 200, 20.0), seg("b", 3, 150, 250, 20.0)]
    assert sides.constraints(segs, always(None), 7) == []


def test_a_chain_of_no_matches_sorts_three_people_onto_two_copies():
    """a and b are opposite, b and c are opposite, so a and c are on the same copy without
    ever having been compared with each other."""
    segs = [seg("a", 3, 100, 300, 30.0), seg("b", 3, 100, 300, 30.0), seg("c", 3, 100, 300, 30.0)]
    rules = [{"a": 0, "b": 1, "says": sides.OPPOSITE, "chromosome": 3, "start_pos": 100,
              "end_pos": 300, "overlap_cm": 30.0},
             {"a": 1, "b": 2, "says": sides.OPPOSITE, "chromosome": 3, "start_pos": 100,
              "end_pos": 300, "overlap_cm": 30.0}]
    placed, clashes = sides.solve(segs, rules)
    assert clashes == []
    assert placed[0]["parity"] == placed[2]["parity"] != placed[1]["parity"]
    assert not any(placed[i]["soft"] for i in range(3))     # no-match statements throughout


def test_a_no_match_beats_a_match_that_contradicts_it():
    """Endogamy makes a positive match between two matches cheap: they are very likely
    related to each other on a line of their own. A no-match cannot happen that way, so it is
    applied first and the match is the one reported as not fitting."""
    segs = [seg("a", 3, 100, 300, 30.0), seg("b", 3, 100, 300, 30.0), seg("c", 3, 100, 300, 30.0)]
    base = {"chromosome": 3, "start_pos": 100, "end_pos": 300, "overlap_cm": 30.0}
    rules = [{"a": 0, "b": 1, "says": sides.OPPOSITE} | base,
             {"a": 1, "b": 2, "says": sides.OPPOSITE} | base,
             {"a": 0, "b": 2, "says": sides.SAME} | base,      # agrees, and is applied
             {"a": 0, "b": 1, "says": sides.SAME} | base]      # cannot be
    placed, clashes = sides.solve(segs, rules)
    assert [(c["a"], c["b"], c["against"]) for c in clashes] == [(0, 1, "opposite")]
    assert placed[0]["parity"] != placed[1]["parity"]


def test_three_people_who_all_fail_to_match_cannot_all_be_true():
    """Two copies cannot hold three people who are pairwise on opposite ones, so one of the
    three comparisons is wrong: identical by state, a merged reading, a mixed kit."""
    segs = [seg(x, 3, 100, 300, 30.0) for x in "abc"]
    base = {"chromosome": 3, "start_pos": 100, "end_pos": 300, "overlap_cm": 30.0}
    rules = [{"a": i, "b": j, "says": sides.OPPOSITE} | base
             for i, j in ((0, 1), (1, 2), (0, 2))]
    _, clashes = sides.solve(segs, rules)
    assert [(c["a"], c["b"], c["says"], c["against"]) for c in clashes] == \
           [(0, 2, sides.OPPOSITE, "same")]


def test_an_anchor_names_both_copies():
    segs = [seg("a", 3, 100, 300, 30.0), seg("b", 3, 100, 300, 30.0)]
    rules = [{"a": 0, "b": 1, "says": sides.OPPOSITE, "chromosome": 3, "start_pos": 100,
              "end_pos": 300, "overlap_cm": 30.0}]
    placed, _ = sides.solve(segs, rules)
    labelled, split = sides.label(segs, placed, {0: "dad"}, ["dad", "mom"])
    assert split == []
    assert labelled[0] == {"side": "dad", "strength": "firm"}
    assert labelled[1] == {"side": "mom", "strength": "firm"}


def test_a_side_read_through_a_match_is_soft():
    segs = [seg("a", 3, 100, 300, 30.0), seg("b", 3, 100, 300, 30.0)]
    placed, _ = sides.solve(segs, sides.constraints(segs, always(True), 7))
    labelled, _ = sides.label(segs, placed, {0: "dad"}, ["dad", "mom"])
    assert labelled[1] == {"side": "dad", "strength": "soft"}


def test_anchors_that_disagree_leave_the_cluster_unlabelled():
    """The comparisons say these two are on opposite copies and the tree says both came
    through the father. One of the two is wrong and there is no telling which."""
    segs = [seg("a", 3, 100, 300, 30.0), seg("b", 3, 100, 300, 30.0)]
    rules = [{"a": 0, "b": 1, "says": sides.OPPOSITE, "chromosome": 3, "start_pos": 100,
              "end_pos": 300, "overlap_cm": 30.0}]
    placed, _ = sides.solve(segs, rules)
    labelled, split = sides.label(segs, placed, {0: "dad", 1: "dad"}, ["dad", "mom"])
    assert labelled == {}
    assert [(s["a"], s["b"], s["says"], s["against"]) for s in split] == \
           [(0, 1, "same", "opposite")]


def test_a_cluster_of_one_gets_no_name():
    segs = [seg("a", 3, 100, 200, 20.0), seg("b", 3, 150, 250, 20.0), seg("c", 7, 10, 20, 9.0)]
    rules = sides.constraints(segs, always(False), 7)
    placed, _ = sides.solve(segs, rules)
    names = sides.cluster_names(segs, placed)
    assert {names[0], names[1]} == {"3a", "3b"}
    assert 2 not in names               # nothing was ever said about it


# ---- end to end, over the fake tree --------------------------------------------------------

def anchored(tree):
    """Tester-1's segment with Tester-2 is confirmed as Parent-1's: he has tested and shares
    it with the same match. That is the anchor everything else is read from."""
    kit_for(tree, "Parent-1", "P400004")
    share(tree, "A100001", "B200002", [SEG])
    share(tree, "P400004", "B200002", [SEG])


def test_a_no_match_puts_a_stranger_s_segment_on_the_other_parent(client, tree):
    """Unknown-0001 shares a stretch with me and has no line to me in the tree, so the walk can
    say nothing about her. He was compared with Tester-2 and shares nothing, and Tester-2's
    overlapping segment is the father's, so his is the mother's."""
    anchored(tree)
    share(tree, "A100001", "GX7000007", [OVER])
    share(tree, "B200002", "GX7000007", [], total=0)        # compared, nothing in common
    client.post("/people/Tester-1/reconstruct")
    got = rows(client.get("/people/Parent-2/reconstruction"))
    assert [(r["match_person"], r["method"], r["confidence"]) for r in got] == \
           [("Unknown-0001", "side", "confirmed")]


def test_segments_that_do_not_overlap_say_nothing_about_each_other(client, tree):
    """The same no-match, but the two stretches are on different parts of the chromosome:
    nobody expects two people to share DNA they do not both have."""
    anchored(tree)
    share(tree, "A100001", "GX7000007", [APART])
    share(tree, "B200002", "GX7000007", [], total=0)
    client.post("/people/Tester-1/reconstruct")
    assert client.get("/people/Parent-2/reconstruction").status_code == 404


def test_a_stranger_who_was_never_compared_stays_unplaced(client, tree):
    anchored(tree)
    share(tree, "A100001", "GX7000007", [OVER])
    client.post("/people/Tester-1/reconstruct")
    assert client.get("/people/Parent-2/reconstruction").status_code == 404


def test_the_sorting_is_reported_with_its_clusters(client, tree):
    anchored(tree)
    share(tree, "A100001", "GX7000007", [OVER])
    share(tree, "B200002", "GX7000007", [], total=0)
    client.post("/people/Tester-1/reconstruct")
    got = {r["match"]: r for r in rows(client.get("/people/Tester-1/segment-sides"))}
    assert got["Tester-2"]["side"] == "Parent-1"
    assert got["Unknown-0001"]["side"] == "Parent-2"
    assert got["Tester-2"]["cluster"] != got["Unknown-0001"]["cluster"]
    assert {got["Tester-2"]["cluster"], got["Unknown-0001"]["cluster"]} == {"1a", "1b"}
    assert got["Unknown-0001"]["strength"] == "firm"
    assert got["Unknown-0001"]["firm_links"] == "1" and got["Unknown-0001"]["soft_links"] == "0"
    assert got["Unknown-0001"]["name"] == "Gus Gedmatch"


def test_a_contradiction_is_recorded_rather_than_resolved(client, tree):
    """Indb-4 and Unknown-0001 both fail to match Tester-2 over the stretch, so both are on the tester's
    mother's copy; then they fail to match each other, which cannot be."""
    anchored(tree)
    for kit in ("GX7000007", "E500005"):
        share(tree, "A100001", kit, [OVER])
        share(tree, "B200002", kit, [], total=0)
    share(tree, "E500005", "GX7000007", [], total=0)
    client.post("/people/Tester-1/reconstruct")
    [clash] = rows(client.get("/people/Tester-1/side-conflicts"))
    assert {clash["match_a"], clash["match_b"]} == {"Indb-4", "Unknown-0001"}
    assert (clash["says"], clash["against"]) == ("opposite", "same")
    assert float(clash["overlap_cm"]) > 7


def test_raising_the_overlap_floor_drops_the_statement(client, tree):
    anchored(tree)
    share(tree, "A100001", "GX7000007", [OVER])
    share(tree, "B200002", "GX7000007", [], total=0)
    client.post("/people/Tester-1/reconstruct", params={"min_overlap": 500})
    assert client.get("/people/Parent-2/reconstruction").status_code == 404


def test_nothing_sorted_yet_is_a_404(client, tree):
    assert client.get("/people/Tester-1/segment-sides").status_code == 404
    assert rows(client.get("/people/Tester-1/side-conflicts")) == []


def test_a_pair_known_only_by_a_total_says_nothing(client, tree):
    """Unknown-0001 and Tester-2 are known to share 40 cM somewhere, but their segments have
    never been downloaded. That is not "they share nothing here", it is "nobody has looked",
    so it cannot put them on opposite copies."""
    anchored(tree)
    share(tree, "A100001", "GX7000007", [OVER])
    share(tree, "B200002", "GX7000007", [], total=40)
    client.post("/people/Tester-1/reconstruct")
    assert client.get("/people/Parent-2/reconstruction").status_code == 404
    assert rows(client.get("/people/Tester-1/side-evidence")) == []


def test_the_evidence_says_what_put_a_segment_where_it_is(client, tree):
    anchored(tree)
    share(tree, "A100001", "GX7000007", [OVER])
    share(tree, "B200002", "GX7000007", [], total=0)
    [row] = rows(client.get("/people/Tester-1/side-evidence"))
    assert {row["match_a"], row["match_b"]} == {"Tester-2", "Unknown-0001"}
    assert (row["says"], row["applied"]) == ("opposite", "yes")
    assert float(row["overlap_cm"]) > 7
    assert {row["cluster_a"], row["cluster_b"]} == {"1a", "1b"}
    assert rows(client.get("/people/Tester-1/side-evidence",
                           params={"match": "Indb-4"})) == []
    assert len(rows(client.get("/people/Tester-1/side-evidence",
                               params={"chromosomes": "1"}))) == 1
    assert rows(client.get("/people/Tester-1/side-evidence",
                           params={"chromosomes": "5"})) == []


def test_a_statement_that_was_dropped_is_marked(client, tree):
    """Indb-4 and Unknown-0001 both fail to match Tester-2, so they are on the same copy;
    their own no-match then cannot be true, and is reported as not applied."""
    anchored(tree)
    for kit in ("GX7000007", "E500005"):
        share(tree, "A100001", kit, [OVER])
        share(tree, "B200002", kit, [], total=0)
    share(tree, "E500005", "GX7000007", [], total=0)
    got = rows(client.get("/people/Tester-1/side-evidence"))
    assert [r["applied"] for r in got].count("no") == 1
    [dropped] = [r for r in got if r["applied"] == "no"]
    assert {dropped["match_a"], dropped["match_b"]} == {"Indb-4", "Unknown-0001"}


def test_an_eight_cm_overlap_is_under_the_floor_by_default(client, tree):
    """A stretch that only just clears a site's own threshold is where its reading is least
    dependable, so the floor is 10 cM, not the 7 or 8 the sites report at."""
    anchored(tree)
    share(tree, "A100001", "GX7000007", [NARROW])
    share(tree, "B200002", "GX7000007", [], total=0)
    client.post("/people/Tester-1/reconstruct")
    assert client.get("/people/Parent-2/reconstruction").status_code == 404
    assert rows(client.get("/people/Tester-1/side-evidence")) == []
    # the same statement counts once the floor is put back at the site's own
    client.post("/people/Tester-1/reconstruct", params={"min_overlap": 7})
    got = rows(client.get("/people/Parent-2/reconstruction"))
    assert [(r["match_person"], r["method"]) for r in got] == [("Unknown-0001", "side")]
