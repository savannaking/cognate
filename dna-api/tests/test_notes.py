"""Private notes on people (setPersonNotes, deletePersonNotes)."""


def notes(client, w):
    return client.get(f"/people/{w}", headers={"Accept": "application/json"}).json()[0]["notes"]


def test_on_someone_from_wikitree(client, tree):
    r = client.put("/people/parent-2/notes", params={"notes": " Ask Tess\nfirst \n"})
    assert r.status_code == 200 and r.text == 'wikitree_id,notes\nParent-2,"Ask Tess\nfirst"\n'
    assert notes(client, "Parent-2") == "Ask Tess\nfirst"
    client.put("/people/Parent-2/notes", params={"notes": "other"})
    assert tree.notes == {"Parent-2": "other"}
    assert client.delete("/people/parent-2/notes").json() == {"deleted": "Parent-2"}
    assert notes(client, "Parent-2") == ""
    assert client.delete("/people/Parent-2/notes").status_code == 404


def test_on_a_private_person(client, tree):
    assert client.put("/people/Unknown-0001/notes", params={"notes": "a"}).status_code == 200
    assert tree.private["Unknown-0001"]["notes"] == "a" and tree.notes == {}
    assert client.delete("/people/Unknown-0001/notes").status_code == 200
    assert not tree.private["Unknown-0001"]["notes"]


def test_refused(client):
    assert client.put("/people/Parent-2/notes", params={"notes": " "}).status_code == 400
    assert client.put("/people/Parent-2/notes").status_code == 400
    assert client.put("/people/Nobody-1/notes", params={"notes": "a"}).status_code == 404


def test_merged_into_a_wikitree_profile(client, tree):
    tree.private["Unknown-0001"]["notes"] = "from the kit"
    tree.notes["Indb-4"] = "mine"
    client.post("/merge", params={"duplicate": "Unknown-0001", "survivor": "Indb-4"})
    assert tree.notes == {"Indb-4": "mine\n\nfrom the kit"}
