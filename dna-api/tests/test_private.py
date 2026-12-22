"""The private extension of the tree: /tree-private (listPrivatePeople, addPrivatePerson,
updatePrivatePerson, renamePrivatePerson, deletePrivatePerson)."""
import csv
import io

from dna_api.private import next_placeholder


def rows(resp, status=200):
    assert resp.status_code == status, resp.text
    assert resp.headers["content-type"].startswith("text/csv")
    return list(csv.DictReader(io.StringIO(resp.text)))


def problem(resp, status):
    assert resp.status_code == status, resp.text
    assert resp.headers["content-type"] == "application/problem+json"
    return resp.json()["detail"]


def kit_ids(client, **q):
    return [r["ged_id"] for r in rows(client.get("/kits/all", params=q))]


def test_made_up_ids_have_a_leading_zero():
    assert next_placeholder("Tester", []) == "Tester-0001"
    assert next_placeholder("tester", ["Tester-0001", "Tester-0007", "Tester-12", "Other-0003"]) == "Tester-0008"
    assert next_placeholder("Le Breton", []) == "Le_Breton-0001"
    assert next_placeholder("X", ["X-0999"]) == "X-01000"


def test_list(client):
    lines = client.get("/tree-private").text.splitlines()
    assert lines[0] == ("wikitree_id,placeholder,given_names,last_name_birth,suffix,sex,"
                        "birth_year,is_living,father,mother,ged_ids,notes")
    by_id = {r["wikitree_id"]: r for r in rows(client.get("/tree-private"))}
    assert by_id["Tester-1"]["ged_ids"] == "A100001" and by_id["Tester-1"]["placeholder"] == "no"
    assert by_id["Two-0001"]["placeholder"] == "yes" and by_id["Two-0001"]["ged_ids"] == ""


def test_tester_placed_through_a_grandparent(client):
    # the kit's person (a private person added when nobody was known) has no parents, so it descends from nobody
    assert "GX7000007" not in kit_ids(client, descendant_of="Ancestor-1")
    # the living parent between the tester and the grandparent
    [dad] = rows(client.post("/tree-private", params={
        "last_name_birth": "Gedmatch", "sex": "m", "father": "Ancestor-1"}), 201)
    assert dad["wikitree_id"] == "Gedmatch-0001"
    assert (dad["placeholder"], dad["is_living"], dad["sex"], dad["given_names"]) == ("yes", "yes", "M", "")
    # the tester: their private person gets the father and a better ID; the kit follows
    rows(client.patch("/tree-private/Unknown-0001", params={"father": "Gedmatch-0001"}))
    [gus] = rows(client.post("/tree-private/Unknown-0001/rename", params={"new_id": "Gedmatch-0002"}))
    assert (gus["wikitree_id"], gus["ged_ids"], gus["father"]) == ("Gedmatch-0002", "GX7000007", "Gedmatch-0001")
    [k] = rows(client.get("/kits/GX7000007"))
    assert k["wikitree_id"] == "Gedmatch-0002"
    assert "GX7000007" in kit_ids(client, descendant_of="Ancestor-1")
    assert "GX7000007" in kit_ids(client, descendant_of="Gedmatch-0001")
    assert {"Gedmatch-0001", "Gedmatch-0002"} <= {r["wikitree_id"] for r in rows(client.get("/tree-private"))}


def test_real_wikitree_id(client):
    [r] = rows(client.post("/tree-private", params={"wikitree_id": "Gedmatch-77", "mother": "Parent-2"}), 201)
    assert (r["wikitree_id"], r["placeholder"], r["mother"]) == ("Gedmatch-77", "no", "Parent-2")


def test_add_refusals(client):
    before = client.get("/tree-private").text
    assert "last_name_birth" in problem(client.post("/tree-private", params={"given_names": "X"}), 400)
    assert "in the WikiTree data" in problem(client.post("/tree-private", params={"wikitree_id": "Indb-4"}), 409)
    assert "not in the WikiTree data or the private people" in problem(
        client.post("/tree-private", params={"last_name_birth": "X", "father": "Nobody-1"}), 400)
    assert "recorded as sex F" in problem(
        client.post("/tree-private", params={"last_name_birth": "X", "father": "Parent-2"}), 400)
    assert "WikiTree ID" in problem(client.post("/tree-private", params={"father": "nohyphen"}), 400)
    # nothing was written by any of them
    assert client.get("/tree-private").text == before
    client.post("/tree-private", params={"wikitree_id": "Gedmatch-77"})
    assert "already a private person" in problem(client.post("/tree-private", params={"wikitree_id": "gedmatch-77"}), 409)


def test_update_and_clear(client):
    client.post("/tree-private", params={"last_name_birth": "Gedmatch", "notes": "a note", "father": "Parent-1"})
    [r] = rows(client.patch("/tree-private/gedmatch-0001", params={
        "given_names": "Gil", "birth_year": "1950", "is_living": "false", "clear": "notes, father"}))
    assert (r["given_names"], r["birth_year"], r["is_living"], r["notes"], r["father"], r["last_name_birth"]) == \
        ("Gil", "1950", "no", "", "", "Gedmatch")
    assert "not there: nope" in problem(client.patch("/tree-private/Gedmatch-0001", params={"clear": "nope"}), 400)
    assert "given and also cleared" in problem(
        client.patch("/tree-private/Gedmatch-0001", params={"father": "Parent-1", "clear": "father"}), 400)
    assert "No private person" in problem(client.patch("/tree-private/Indb-4", params={"notes": "x"}), 404)


def test_no_loops(client):
    client.post("/tree-private", params={"last_name_birth": "Gedmatch"})
    client.post("/tree-private", params={"last_name_birth": "Gedmatch", "father": "Gedmatch-0001"})
    assert "loop" in problem(client.patch("/tree-private/Gedmatch-0001", params={"father": "Gedmatch-0002"}), 400)
    assert "own father" in problem(client.patch("/tree-private/Gedmatch-0001", params={"father": "Gedmatch-0001"}), 400)


def test_rename_to_real_id_follows_kits_and_children(client):
    client.post("/tree-private", params={"last_name_birth": "Gedmatch", "sex": "M"})
    client.post("/tree-private", params={"last_name_birth": "Gedmatch", "father": "Gedmatch-0001"})
    client.patch("/kits/GX7000007", params={"wikitree_id": "Gedmatch-0001"})
    [r] = rows(client.post("/tree-private/Gedmatch-0001/rename", params={"new_id": "Gedmatch-501"}))
    assert (r["wikitree_id"], r["placeholder"], r["ged_ids"]) == ("Gedmatch-501", "no", "GX7000007")
    [child] = [x for x in rows(client.get("/tree-private")) if x["wikitree_id"] == "Gedmatch-0002"]
    assert child["father"] == "Gedmatch-501"
    assert "someone in the tree" in problem(client.post("/tree-private/Gedmatch-501/rename",
                                                        params={"new_id": "Indb-4"}), 409)


def test_delete(client):
    client.post("/tree-private", params={"last_name_birth": "Gedmatch"})
    client.post("/tree-private", params={"last_name_birth": "Gedmatch", "father": "Gedmatch-0001"})
    client.patch("/kits/GX7000007", params={"wikitree_id": "Gedmatch-0002"})
    assert "children Gedmatch-0002" in problem(client.delete("/tree-private/Gedmatch-0001"), 409)
    assert "kits GX7000007" in problem(client.delete("/tree-private/Gedmatch-0002"), 409)
    client.post("/tree-private", params={"last_name_birth": "Gedmatch"})
    r = client.delete("/tree-private/gedmatch-0003")
    assert r.status_code == 200 and r.json() == {"deleted": "Gedmatch-0003"}
    assert "No private person" in problem(client.delete("/tree-private/Gedmatch-0003"), 404)
