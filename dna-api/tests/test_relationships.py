"""findRelationships and treeCompleteness, over the fake tree.

In the fixture, Tester-1 is the daughter of Parent-1 and Parent-2, Indb-4 is Parent-1's
daughter by an unrecorded mother, Tester-3 is Tester-1's son, and Tester-2 descends from
Ancestor-1 through a private father, as Parent-1 does.
"""
import csv
import io

import pytest
from fastapi.testclient import TestClient

from dna_api.app import create_app
from dna_api.relationships import label
from conftest import FakeTree, settings


@pytest.fixture
def client():
    return TestClient(create_app(settings(), FakeTree()), base_url="http://localhost")


def rows(response):
    assert response.status_code == 200, response.text
    return list(csv.DictReader(io.StringIO(response.text)))


def test_half_siblings_share_one_parent(client):
    got = rows(client.get("/relationships", params={"a": "Tester-1", "b": "Indb-4"}))
    assert len(got) == 1
    assert got[0]["relationship"] == "sibling"
    assert got[0]["half"] == "yes"                 # only Parent-1 is shared, not the couple
    assert got[0]["ancestors"] == "Parent-1"
    assert (got[0]["a_gens"], got[0]["b_gens"]) == ("1", "1")
    assert got[0]["a_side"] == "Parent-1"


def test_cousins_through_a_shared_grandparent(client):
    got = rows(client.get("/relationships", params={"a": "Tester-1", "b": "Tester-2"}))
    assert [(r["relationship"], r["ancestors"]) for r in got] == [("1st cousin", "Ancestor-1")]


def test_the_closer_line_hides_the_one_above_it(client):
    """Tester-1 and Indb-4 both descend from Ancestor-1 too, through Parent-1, so that line
    is not a relationship of its own."""
    got = rows(client.get("/relationships", params={"a": "Tester-1", "b": "Indb-4"}))
    assert "Ancestor-1" not in [r["ancestors"] for r in got]


def test_an_aunt_is_named_from_the_first_person(client):
    got = rows(client.get("/relationships", params={"a": "Tester-3", "b": "Indb-4"}))
    assert got[0]["relationship"] == "aunt or uncle"
    flipped = rows(client.get("/relationships", params={"a": "Indb-4", "b": "Tester-3"}))
    assert flipped[0]["relationship"] == "nephew or niece"


def test_a_direct_ancestor_is_a_relationship(client):
    got = rows(client.get("/relationships", params={"a": "Tester-3", "b": "Parent-1"}))
    assert got[0]["relationship"] == "grandparent"


def test_unrelated_people_get_no_rows(client):
    got = rows(client.get("/relationships", params={"a": "Tester-1", "b": "Stranger-9"}))
    assert got == []


def test_max_gens_can_cut_a_line_off(client):
    assert rows(client.get("/relationships",
                           params={"a": "Tester-1", "b": "Tester-2", "max_gens": 1})) == []


def test_an_unknown_person_is_404(client):
    assert client.get("/relationships", params={"a": "Tester-1", "b": "Nobody-9"}).status_code == 404


def test_an_id_without_a_number_is_400(client):
    assert client.get("/relationships", params={"a": "Tester-1", "b": "nope"}).status_code == 400


def test_completeness_counts_places_per_generation(client):
    got = rows(client.get("/people/Tester-1/tree-completeness", params={"generations": 3}))
    assert [(r["generation"], r["slots"], r["known"], r["percent"]) for r in got] == \
           [("1", "2", "2", "100.0"), ("2", "4", "1", "25.0")]


def test_labels_read_the_way_genealogists_write_them():
    assert label(3, 3) == "2nd cousin"
    assert label(3, 4) == "2nd cousin once removed"
    assert label(3, 5) == "2nd cousin twice removed"
    assert label(4, 2) == "1st cousin twice removed"
    assert label(3, 1) == "grand-aunt or uncle"
    assert label(4, 1) == "great-grand-aunt or uncle"
    assert label(0, 3) == "great-grandchild"
    assert label(5, 0) == "2nd great-grandparent"
