"""Parent overrides: links made on WikiTree that the WikiTree data doesn't have yet (overrides.py)."""
from conftest import DB

from dna_api.overrides import status


def rows(text):
    head, *body = text.strip().splitlines()
    cols = head.split(",")
    return [dict(zip(cols, line.split(","))) for line in body]


def test_set_list_and_delete(client):
    assert rows(client.get("/tree-overrides").text) == []
    r = client.put("/tree-overrides/parent-2", params={"father": "Ancestor-1", "note": "on WikiTree"})
    assert r.status_code == 200
    [o] = rows(r.text)
    assert (o["wikitree_id"], o["father"], o["mother"], o["status"], o["note"]) == \
           ("Parent-2", "Ancestor-1", "", "pending", "on WikiTree")
    assert rows(client.get("/tree-overrides").text)[0]["wikitree_id"] == "Parent-2"
    assert client.delete("/tree-overrides/Parent-2").json() == {"deleted": "Parent-2"}
    assert client.delete("/tree-overrides/Parent-2").status_code == 404


def test_the_override_is_used_everywhere(client):
    client.put("/tree-overrides/Parent-2", params={"father": "Ancestor-1"})
    person = client.get("/people/Parent-2").text
    assert "Ancestor-1" in person
    assert "Parent-2" in client.get("/people/Ancestor-1").text          # now one of the children


def test_replacing_an_override(client):
    client.put("/tree-overrides/Parent-2", params={"father": "Ancestor-1", "note": "a"})
    [o] = rows(client.put("/tree-overrides/Parent-2", params={"mother": "Indb-4"}).text)
    assert (o["father"], o["mother"], o["note"]) == ("", "Indb-4", "a")    # note kept


def test_setting_what_the_wikitree_has_removes_a_wrong_override(client):
    # WikiTree: Indb-4's father is Parent-1; the override hides him
    client.put("/tree-overrides/Indb-4", params={"father": "Ancestor-1"})
    assert "Ancestor-1" in client.get("/people/Indb-4").text
    r = client.put("/tree-overrides/Indb-4", params={"father": "Parent-1"})
    assert r.status_code == 200
    [o] = rows(r.text)
    assert (o["father"], o["status"]) == ("Parent-1", "removed (WikiTree has these)")
    assert rows(client.get("/tree-overrides").text) == []
    person = client.get("/people/Indb-4").text
    assert "Parent-1" in person and "Ancestor-1" not in person


def test_rules(client):
    def detail(**params):
        w = params.pop("who", "Parent-2")
        r = client.put(f"/tree-overrides/{w}", params=params)
        assert r.status_code >= 400, r.text
        return r.status_code, r.json()["detail"]

    assert "father, mother or both" in detail()[1]
    assert detail(who="Nobody-1", father="Ancestor-1")[0] == 404
    assert "updatePrivatePerson" in detail(who="Tester-1", father="Ancestor-1")[1]
    assert detail(father="Nobody-1")[0] == 404
    assert "own father" in detail(who="Parent-1", father="Parent-1")[1]
    assert "sex F" in detail(who="Indb-4", father="Parent-2")[1]
    assert "sex M" in detail(mother="Ancestor-1")[1]
    assert "loop" in detail(who="Ancestor-1", father="Parent-1")[1]
    status_code, text = detail(who="Indb-4", father="Parent-1")
    assert status_code == 409 and "already records" in text


def test_status():
    base = {"in_wikitree": True, "father": None, "mother": "Model-30", "wikitree_father": "X-1"}
    assert status(base | {"wikitree_mother": None}) == "pending"
    assert status(base | {"wikitree_mother": "Model-30"}) == "WikiTree caught up, can delete"
    assert status(base | {"wikitree_mother": "Other-2"}) == "WikiTree disagrees"
    assert status(base | {"in_wikitree": False, "wikitree_mother": None}) == "not in the WikiTree data"
    # only the parents the override sets are compared
    assert status({"in_wikitree": True, "father": "A-1", "mother": "B-2",
                   "wikitree_father": "A-1", "wikitree_mother": None}) == "pending"


def test_status_reported_against_wikitree(tree, client):
    client.put("/tree-overrides/Indb-4", params={"father": "Ancestor-1"})   # WikiTree: Parent-1
    assert rows(client.get("/tree-overrides").text)[0]["status"] == "WikiTree disagrees"
    assert rows(client.get("/tree-overrides").text)[0]["wikitree_father"] == DB["Indb-4"].father
