"""Undo in the API: which requests are recorded as changes, under what name, and the answers.
What an undo does to the rows is in test_undo_sql.py."""
import uuid
from urllib.parse import quote

import pytest

from dna_api.changes import change_of
from dna_api.tree import CHANGE

ID = str(uuid.uuid4())


@pytest.fixture
def named(tree, monkeypatch):
    """The change each write to the database was made under."""
    out = []
    for name in ("insert_private", "delete_private", "save_reconstruction"):
        real = getattr(tree, name)
        monkeypatch.setattr(tree, name, lambda *a, real=real: (out.append(CHANGE.get()), real(*a))[1])
    return out


def test_requests_with_one_id_are_one_change(client, named):
    headers = {"X-Change-Id": ID, "X-Change-Label": quote("Added Zoë  Tester\n")}
    for given in ("Zoë", "Yan"):
        assert client.post("/tree-private", params={"given_names": given, "last_name_birth": "Tester"},
                           headers=headers).status_code == 201
    assert named == [(ID, "Added Zoë Tester")] * 2
    assert CHANGE.get() is None


def test_a_request_without_one_names_itself(client, named):
    assert client.delete("/tree-private/Unknown-0001").status_code in (200, 409)
    client.post("/tree-private", params={"last_name_birth": "Tester"}, headers={"X-Change-Id": "nonsense"})
    assert [label for _, label in named][-1] == "Added a person"
    assert uuid.UUID(named[-1][0])


@pytest.mark.parametrize("method, path, label", [
    ("DELETE", "/tree-private/Tester-1", "Deleted Tester-1"),
    ("POST", "/tree-private/Tester-1/rename", "Changed the ID of Tester-1"),
    ("PATCH", "/people/Tester-1/tags", "Changed the tags of Tester-1"),
    ("PUT", "/people/Tester-1/notes", "Changed the notes on Tester-1"),
    ("DELETE", "/people/Tester-1/notes", "Changed the notes on Tester-1"),
    ("GET", "/tree-private", None),
    ("POST", "/people/Tester-1/reconstruct", None),
    ("POST", "/segments/import", None),
    ("POST", "/wikitree/family", None),
    ("POST", f"/changes/{ID}/undo", None),
])
def test_what_is_recorded(method, path, label):
    change = change_of(method, path, {"x-change-id": ID})
    assert change == (label and (ID, label))


def test_list(client, tree):
    tree.change_log = [{"change_id": ID, "label": "Deleted Tess", "made_at": "2026-12-22T21:00:00+00:00", "undone_at": None}]
    assert client.get("/changes").json() == tree.change_log
    assert client.get("/changes", params={"limit": 0}).status_code == 400


def test_undo_and_redo(client, tree, monkeypatch):
    asked = []
    monkeypatch.setattr(client.app.state.sync, "person_added", asked.append)
    who = {"wikitree_id": "Sample-10", "is_living": False}
    tree.undo_answer = {"label": "Deleted Sam", "undone": True, "people": ["Sample-10"], "restored": [who]}
    r = client.post(f"/changes/{ID}/undo")
    assert r.json() == {"label": "Deleted Sam", "undone": True, "people": ["Sample-10"]}
    assert tree.undone == (ID, False) and asked == [who]        # a stand-in is fetched again
    client.post(f"/changes/{ID}/redo")
    assert tree.undone == (ID, True)


def test_refused(client, tree):
    assert client.post(f"/changes/{ID}/undo").status_code == 404
    assert client.post("/changes/1/undo").status_code == 400
    tree.undo_answer = {"refused": "Tess has been changed since."}
    r = client.post(f"/changes/{ID}/undo")
    assert (r.status_code, r.json()["title"], r.json()["detail"]) == (409, "Can't undo this", "Tess has been changed since.")
