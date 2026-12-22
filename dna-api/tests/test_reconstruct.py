"""Reconstructed ancestors, over the fake tree.

Tester-3 is Tester-1's son; Tester-1 is Parent-1 and Parent-2's daughter; Parent-1 and
Tester-2's father both descend from Ancestor-1, so Tester-2 shares exactly one line with
them, headed by Ancestor-1 alone.
"""
import csv
import io

import pytest
from fastapi.testclient import TestClient

from dna_api.app import create_app
from dna_api.reconstruct import merged_cm, overlapping
from conftest import FakeTree, settings

SEG = [1, 1_000_000, 20_000_000, 30.0]            # one segment, well over any floor


@pytest.fixture
def tree():
    return FakeTree()


@pytest.fixture
def client(tree):
    return TestClient(create_app(settings(), tree), base_url="http://localhost")


def kit_for(tree, wikitree_id, ged_id):
    """Give someone in the tree a GEDmatch kit."""
    kit_id = max(k["kit_id"] for k in tree.rows) + 1
    tree.rows.append({"kit_id": kit_id, "site": "GEDmatch", "ged_id": ged_id,
                      "wikitree_id": wikitree_id, "notes": None,
                      "ancestry_id": None, "ftdna_kit": None, "y_haplogroup": None,
                      "mt_haplogroup": None})
    return ged_id


def share(tree, a, b, segs, total=30.0):
    tree.matches[tuple(sorted((a, b)))] = {"total_cm": total, "segs": segs, "site": "GEDmatch"}


def rows(response):
    assert response.status_code == 200, response.text
    return list(csv.DictReader(io.StringIO(response.text)))


def test_one_shared_line_walks_the_segment_up(client, tree):
    """Tester-3 and Tester-2 share only Ancestor-1's line, so the segment can only have come
    down it: through his mother, her father, and him. His mother tested, so she is not one of
    the reconstructed ancestors, though the segment is still recorded as hers."""
    share(tree, "C300003", "B200002", [SEG])
    got = rows(client.post("/people/Tester-3/reconstruct"))
    assert {r["ancestor"] for r in got} == {"Parent-1", "Ancestor-1"}
    assert rows(client.get("/people/Tester-1/reconstruction"))[0]["ancestor"] == "Tester-1"
    assert all(r["provisional"] == "1" for r in got)        # one line of descent so far


def two_lines_through_one_parent(tree):
    """Give Tester-2 a second line to Tester-3: one through his grandfather Parent-1, one
    through his grandmother Parent-2. Both run through his mother, as Carl Demo's two
    relationships to a tester can both run through her mother."""
    tree.private["Side-1"] = {"wikitree_id": "Side-1", "given_names": "Sidonie",
                              "last_name_birth": "Side", "suffix": None, "gender": "F",
                              "birth_year": None, "is_living": False, "father": None,
                              "mother": None, "notes": None}
    tree.private["Mom-2"] = {"wikitree_id": "Mom-2", "given_names": "Mona",
                             "last_name_birth": "Two", "suffix": None, "gender": "F",
                             "birth_year": None, "is_living": False, "father": None,
                             "mother": "Side-1", "notes": None}
    tree.private["Tester-2"]["mother"] = "Mom-2"
    tree.overrides["Parent-2"] = {"wikitree_id": "Parent-2", "father": "", "mother": "Side-1",
                                  "note": ""}


def test_several_lines_on_one_side_still_place_the_segment(client, tree):
    """Both lines lead through Tester-1, so the segment is hers; above her they part, so the
    walk stops there rather than guessing which grandparent it came from."""
    two_lines_through_one_parent(tree)
    share(tree, "C300003", "B200002", [SEG])
    got = rows(client.post("/people/Tester-3/reconstruct"))
    assert got == []                           # the one ancestor reached is a tester herself
    detail = rows(client.get("/people/Tester-1/reconstruction"))
    assert [r["confidence"] for r in detail] == ["provisional"]   # leans on the tree


def test_a_third_person_on_one_line_breaks_the_tie(client, tree):
    """Indb-4 is related to Tester-3 only through Parent-1, and shares the stretch with both
    him and Tester-2, so Tester-2's segment is on the Parent-1 line after all."""
    two_lines_through_one_parent(tree)
    share(tree, "C300003", "B200002", [SEG])
    share(tree, "C300003", "E500005", [SEG])
    share(tree, "B200002", "E500005", [SEG])          # the two matches share it as well
    client.post("/people/Tester-3/reconstruct")
    detail = rows(client.get("/people/Parent-1/reconstruction"))
    assert {(r["match_person"], r["method"]) for r in detail} == \
           {("Tester-2", "triangulated"), ("Indb-4", "named")}


def test_a_tie_is_not_broken_by_someone_who_shares_it_with_me_alone(client, tree):
    """Without a comparison between the two matches, overlapping me is not enough: they could
    be on the tester's two different copies of the chromosome. The pair is reported as a gap instead."""
    two_lines_through_one_parent(tree)
    share(tree, "C300003", "B200002", [SEG])
    share(tree, "C300003", "E500005", [SEG])
    gaps = rows(client.get("/people/Tester-3/reconstruction-gaps"))
    assert [(g["match_a"], g["match_b"], g["at"]) for g in gaps] == \
           [("Indb-4", "Tester-2", "Tester-1")]
    client.post("/people/Tester-3/reconstruct")
    detail = rows(client.get("/people/Parent-1/reconstruction"))
    assert {r["match_person"] for r in detail} == {"Indb-4"}


def test_two_tie_breakers_pointing_different_ways_settle_nothing(client, tree):
    """Indb-4 is on the Parent-1 line and Mom-2 on the Parent-2 line; both share the stretch,
    so it is on two different copies and says nothing about this one."""
    two_lines_through_one_parent(tree)
    kit_for(tree, "Mom-2", "MM600006")
    share(tree, "C300003", "B200002", [SEG])
    for other in ("E500005", "MM600006"):
        share(tree, "C300003", other, [SEG])
        share(tree, "B200002", other, [SEG])
    client.post("/people/Tester-3/reconstruct")
    detail = rows(client.get("/people/Parent-1/reconstruction"))
    assert "Tester-2" not in {r["match_person"] for r in detail}


def test_max_gens_stops_the_walk(client, tree):
    share(tree, "C300003", "B200002", [SEG])
    rows(client.post("/people/Tester-3/reconstruct", params={"max_gens": 1}))
    assert [r["ancestor"] for r in rows(client.get("/people/Tester-1/reconstruction"))] \
        == ["Tester-1"]
    assert client.get("/people/Parent-1/reconstruction").status_code == 404


def test_a_tested_parent_puts_the_segment_on_their_side(client, tree):
    """Parent-1 has tested and shares the segment with the same match, so it came through
    him: no tree reasoning, and it is not provisional."""
    kit_for(tree, "Parent-1", "P400004")
    share(tree, "A100001", "B200002", [SEG])
    share(tree, "P400004", "B200002", [SEG])
    got = rows(client.post("/people/Tester-1/reconstruct"))
    assert "Parent-1" not in {r["ancestor"] for r in got}   # he tested: not rebuilt from her
    detail = rows(client.get("/people/Parent-1/reconstruction"))
    assert (detail[0]["method"], detail[0]["confidence"]) == ("parent", "confirmed")


def test_a_tested_parent_who_does_not_share_it_names_their_spouse(client, tree):
    """The grandmother case: Parent-1 was compared with the match and shares nothing, so the
    segment came through Parent-2, who has never tested."""
    kit_for(tree, "Parent-1", "P400004")
    share(tree, "A100001", "B200002", [SEG])
    share(tree, "P400004", "B200002", [], total=0)          # compared, shares nothing
    got = rows(client.post("/people/Tester-1/reconstruct"))
    assert "Parent-2" in {r["ancestor"] for r in got}
    detail = rows(client.get("/people/Parent-2/reconstruction"))
    assert detail[0]["method"] == "parent"
    assert detail[0]["confidence"] == "confirmed"


def test_a_parent_known_only_by_a_total_does_not_rule_their_side_out(client, tree):
    """Parent-1 and the match are known to share 40 cM somewhere, but nobody has downloaded
    their segments. Not seeing this stretch among segments that were never fetched is not
    evidence that he does not carry it, so the walk falls back on the shared line."""
    kit_for(tree, "Parent-1", "P400004")
    share(tree, "A100001", "B200002", [SEG])
    share(tree, "P400004", "B200002", [], total=40)
    got = rows(client.post("/people/Tester-1/reconstruct"))
    assert "Parent-2" not in {r["ancestor"] for r in got}
    assert "Ancestor-1" in {r["ancestor"] for r in got}      # by the line, not by his kit


def test_an_untested_parent_says_nothing_either_way(client, tree):
    """Parent-1 having no kit is not evidence that the segment missed him, so the walk goes
    by the shared line instead, which here runs through him."""
    share(tree, "A100001", "B200002", [SEG])
    got = rows(client.post("/people/Tester-1/reconstruct"))
    assert "Parent-2" not in {r["ancestor"] for r in got}
    assert "Parent-1" in {r["ancestor"] for r in got}


def test_a_match_with_no_shared_ancestor_is_not_used(client, tree):
    share(tree, "A100001", "GX7000007", [SEG])
    assert client.post("/people/Tester-1/reconstruct").text.strip().splitlines()[1:] == []


def test_the_x_chromosome_is_left_out(client, tree):
    share(tree, "C300003", "B200002", [[23, 1_000_000, 20_000_000, 30.0]])
    assert client.post("/people/Tester-3/reconstruct").text.strip().splitlines()[1:] == []


def test_short_segments_are_left_out(client, tree):
    share(tree, "C300003", "B200002", [[1, 1_000_000, 2_000_000, 5.0]])
    assert client.post("/people/Tester-3/reconstruct",
                       params={"min_cm": 7}).text.strip().splitlines()[1:] == []


def test_rebuilding_replaces_this_tester_s_work(client, tree):
    share(tree, "C300003", "B200002", [SEG])
    client.post("/people/Tester-3/reconstruct")
    client.post("/people/Tester-3/reconstruct")
    detail = rows(client.get("/people/Ancestor-1/reconstruction"))
    assert len(detail) == 1

def test_the_detail_names_the_match_it_came_from(client, tree):
    share(tree, "C300003", "B200002", [SEG])
    client.post("/people/Tester-3/reconstruct")
    [row] = rows(client.get("/people/Parent-1/reconstruction"))
    assert (row["match_person"], row["match_kit"], row["base_kit"]) == \
           ("Tester-2", "B200002", "C300003")
    assert row["site"] == "GEDmatch"


def test_the_list_shows_every_reconstruction(client, tree):
    share(tree, "C300003", "B200002", [SEG])
    client.post("/people/Tester-3/reconstruct")
    assert {r["ancestor"] for r in rows(client.get("/reconstructions"))} == \
           {"Parent-1", "Ancestor-1"}


def test_someone_with_their_own_kit_is_not_a_reconstructed_ancestor(client, tree):
    """Rebuilding a tester from a descendant's matches says nothing their own kit does not
    say outright, so they are left off the list. What came through them is still recorded,
    because that is what puts a descendant's stretch on one side or the other."""
    share(tree, "C300003", "B200002", [SEG])
    client.post("/people/Tester-3/reconstruct")
    listed = {r["ancestor"] for r in rows(client.get("/reconstructions"))}
    assert "Tester-1" not in listed            # she has a kit of her own
    assert rows(client.get("/people/Tester-1/reconstruction"))      # the record is still there
    kit_for(tree, "Ancestor-1", "AN800008")    # give him one too, and he drops off as well
    client.post("/people/Tester-3/reconstruct")
    assert {r["ancestor"] for r in rows(client.get("/reconstructions"))} == {"Parent-1"}


def test_an_ancestor_with_nothing_assigned_is_404(client):
    assert client.get("/people/Parent-2/reconstruction").status_code == 404


def test_a_tester_with_no_kit_is_404(client):
    assert client.post("/people/Parent-2/reconstruct").status_code == 404


def test_overlapping_wants_most_of_the_stretch():
    assert overlapping((0, 100), (0, 60))
    assert not overlapping((0, 100), (80, 200))


def test_cm_counts_one_stretch_once():
    """Two matches over the same DNA are one piece of the ancestor, not two."""
    same = [{"chromosome": 1, "start_pos": 0, "end_pos": 100, "cm": 10},
            {"chromosome": 1, "start_pos": 50, "end_pos": 150, "cm": 12}]
    apart = [{"chromosome": 1, "start_pos": 0, "end_pos": 100, "cm": 10},
             {"chromosome": 2, "start_pos": 0, "end_pos": 100, "cm": 12}]
    assert merged_cm(same) == 12.0
    assert merged_cm(apart) == 22.0


# ---- which copy of a chromosome a segment sits on (a tested child says) --------------------

SAME = [1, 1_200_000, 19_000_000, 25.0]        # inside SEG, so pins over it apply


def stranger(tree, wikitree_id, ged_id, father=None, mother=None):
    """Someone with no line to anybody, unless given a parent."""
    tree.private[wikitree_id] = {"wikitree_id": wikitree_id, "given_names": "No",
                                 "last_name_birth": "Body", "suffix": None, "gender": "F",
                                 "birth_year": None, "is_living": False, "father": father,
                                 "mother": mother, "notes": None}
    return kit_for(tree, wikitree_id, ged_id)


def pinned_tree(tree):
    """Tester-1's father has tested, and a match of hers shares the stretch with him and with
    her son, which pins the transmitted copy to her father's side there."""
    kit_for(tree, "Parent-1", "P400004")
    kit_for(tree, "Stranger-9", "S500005")
    share(tree, "A100001", "S500005", [SEG])        # the match and Tester-1
    share(tree, "P400004", "S500005", [SEG])        # ... and her father: his side, confirmed
    share(tree, "C300003", "S500005", [SEG])        # ... and her son: the transmitted copy


def test_a_tested_child_puts_a_segment_on_a_copy(client, tree):
    pinned_tree(tree)
    client.post("/people/Tester-1/reconstruct")
    detail = rows(client.get("/people/Parent-1/reconstruction"))
    assert {r["copy"] for r in detail} == {"transmitted"}


def test_the_same_copy_gives_a_side_the_walk_could_not(client, tree):
    """A match with no line to Tester-1 at all, on the copy her father's side is known to be
    at that stretch: the segment is his, with no tree reasoning about the match."""
    pinned_tree(tree)
    stranger(tree, "Unrelated-1", "U600006")
    share(tree, "A100001", "U600006", [SAME])
    share(tree, "C300003", "U600006", [SAME])
    client.post("/people/Tester-1/reconstruct")
    detail = rows(client.get("/people/Parent-1/reconstruction"))
    assert len(detail) == 2
    assert [r["method"] for r in detail if r["match_kit"] == "U600006"] == ["copy"]


def test_the_other_copy_gives_the_other_parent(client, tree):
    """The negative evidence: compared with the son and not sharing there, so the segment is
    on the copy he did not get, which is the one from Tester-1's mother."""
    pinned_tree(tree)
    stranger(tree, "Unrelated-1", "U600006")
    share(tree, "A100001", "U600006", [SAME])
    share(tree, "C300003", "U600006", [], total=0)  # compared, shares nothing: the other copy
    got = rows(client.post("/people/Tester-1/reconstruct"))
    assert {r["ancestor"] for r in got} == {"Parent-2"}      # her father tested; her mother
    detail = rows(client.get("/people/Parent-2/reconstruction"))
    assert [(r["method"], r["copy"]) for r in detail] == [("copy", "untransmitted")]


def test_never_compared_with_the_child_leaves_the_copy_unknown(client, tree):
    """And the pair is reported, since comparing them would settle it."""
    pinned_tree(tree)
    stranger(tree, "Unrelated-1", "U600006")
    share(tree, "A100001", "U600006", [SAME])
    got = rows(client.post("/people/Tester-1/reconstruct"))
    assert "Parent-2" not in {r["ancestor"] for r in got}
    gaps = rows(client.get("/people/Tester-1/reconstruction-gaps"))
    assert ("Tester-3", "Unrelated-1") in {(g["match_a"], g["match_b"]) for g in gaps}
    # each kit names its site, so a reader can tell a pair GEDmatch can compare in bulk from
    # one that is a match page at a time
    gap = next(g for g in gaps if (g["match_a"], g["match_b"]) == ("Tester-3", "Unrelated-1"))
    assert gap["kits_b"] == "U600006 (GEDmatch)"


def test_a_match_on_the_childs_other_side_does_not_count_as_transmitted(client, tree):
    """Tester-3's father's side is not Tester-1's: a match who shares with the son through
    him could be on either of her copies, so the copy stays unknown."""
    pinned_tree(tree)
    tree.private["Dad-3"] = {"wikitree_id": "Dad-3", "given_names": "Dan", "last_name_birth":
                             "Three", "suffix": None, "gender": "M", "birth_year": None,
                             "is_living": False, "father": None, "mother": None, "notes": None}
    tree.private["Tester-3"]["father"] = "Dad-3"
    stranger(tree, "Cousin-3", "X700007", father="Dad-3")
    share(tree, "A100001", "X700007", [SAME])
    share(tree, "C300003", "X700007", [SAME])       # through his father, not through her
    client.post("/people/Tester-1/reconstruct")
    detail = rows(client.get("/people/Parent-1/reconstruction"))
    assert [r["copy"] for r in detail if r["match_kit"] == "X700007"] == []
    assert {r["ancestor"] for r in detail} == {"Parent-1"}


def test_sides_lists_the_stretches_by_parent(client, tree):
    pinned_tree(tree)
    client.post("/people/Tester-1/reconstruct")
    got = rows(client.get("/people/Tester-1/sides"))
    assert [(r["side"], r["copy"], r["segments"]) for r in got] == \
        [("Parent-1", "transmitted", "1")]
    assert got[0]["name"] == "Paul Parent"


def test_sides_is_404_without_any(client, tree):
    assert client.get("/people/Tester-1/sides").status_code == 404
