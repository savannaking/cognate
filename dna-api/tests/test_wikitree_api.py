"""Asking the WikiTree API and reading its answers (wikitree_api.py), and which changes ask for
a fetch. Nothing here goes near the network: the answers are made up."""
import email.message
import io
import json
import urllib.error
import urllib.parse

import pytest
from fastapi.testclient import TestClient

from conftest import FakeTree, settings
from dna_api.app import create_app
from dna_api.wikitree_api import NotSignedIn, NotOnWikiTree, WikiTreeApi, WikiTreeUnavailable, profile_row

FULL = {"Id": 101, "Name": "De Sample-1", "Prefix": "", "FirstName": "Ann", "MiddleName": "May",
        "RealName": "Annie", "Nicknames": None, "LastNameAtBirth": "De Sample", "LastNameCurrent": "Example",
        "Suffix": "", "Gender": "Female", "BirthDate": "1822-12-00", "DeathDate": "0000-00-00",
        "BirthLocation": "Springfield", "DeathLocation": "", "Father": 102, "Mother": 0, "IsLiving": 0,
        "Privacy": 60, "NoChildren": 0, "Touched": "20260102030405",
        "Spouses": {"103": {"Id": 103, "Name": "Example-3", "marriage_date": "1845-05-06",
                            "marriage_location": "Shelbyville",
                            "data_status": {"marriage_date": "certain", "marriage_location": ""}}},
        "Categories": ["Springfield, Pioneers", "Category:Some_Thing"]}


def api(*answers):
    """An API whose requests get these answers, in turn; `.asked` lists the parameters sent."""
    left, asked = list(answers), []

    def opener(req, timeout):
        asked.append(dict(urllib.parse.parse_qsl(req.data.decode())) | {"cookie": req.get_header("Cookie")})
        a = left.pop(0)
        if isinstance(a, Exception):
            raise a
        a, headers = a if isinstance(a, tuple) else (a, [])
        res = io.BytesIO(a if isinstance(a, bytes) else json.dumps(a).encode())
        res.headers = email.message.Message()
        for line in headers:
            res.headers["Set-Cookie"] = line
        return res
    w = WikiTreeApi("https://wikitree.invalid/api.php", pause=0, opener=opener)
    w.asked = asked
    return w


def test_a_full_profile():
    r = profile_row(FULL)
    assert (r["id"], r["wikitree_id"], r["given_names"], r["preferred_name"]) == (101, "De_Sample-1", "Ann May", "Annie")
    assert (r["gender"], r["birth_date"], r["death_date"]) == ("F", "18221200", None)
    assert (r["father_id"], r["mother_id"], r["is_living"], r["privacy"]) == (102, None, False, 60)
    assert r["prefix"] is None and r["nicknames"] is None and r["death_place"] is None
    assert r["categories"] == ["Some_Thing", "Springfield,_Pioneers"]
    assert r["spouses"] == [{"id": 103, "date": "18450506", "place": "Shelbyville",
                             "date_status": "certain", "place_status": None}]


def test_what_wikitree_leaves_out_is_left_out():
    r = profile_row({"Id": 5, "Name": "Example-5", "Father": None, "Privacy": 20})
    assert r == {"id": 5, "wikitree_id": "Example-5", "privacy": 20}
    assert profile_row({"Id": -5, "Name": "Example-5"}) is None
    assert profile_row({"Id": 5}) is None


def test_the_other_shapes_marriages_come_in():
    r = profile_row({"Id": 5, "Name": "Example-5", "Spouses": [
        {"Id": 6, "MarriageDate": "1900-00-00", "MarriageLocation": "Ogdenville"}, {"Id": -1}]})
    assert r["spouses"] == [{"id": 6, "date": "19000000", "place": "Ogdenville",
                             "date_status": None, "place_status": None}]
    assert profile_row({"Id": 5, "Name": "Example-5", "Spouses": []})["spouses"] == []


def test_one_person():
    w = api([{"status": "", "resultByKey": {"Old-9": {"Id": 9, "status": "Redirected to 101/Sample-1"}},
              "people": {"101": {"Id": 101, "Name": "Sample-1", "Father": 102}}}])
    assert w.person("Old-9")["wikitree_id"] == "Sample-1"       # merged into it on WikiTree
    [q] = w.asked
    assert (q["action"], q["keys"], q["appId"]) == ("getPeople", "Old-9", "cognate")
    assert "Bio" not in q["fields"].split(",")


def test_nobody_there():
    with pytest.raises(NotOnWikiTree):
        api([{"status": "", "people": [],
              "resultByKey": {"Nobody-1": {"Id": None, "status": "Invalid profile"}}}]).person("Nobody-1")


@pytest.mark.parametrize("answer", [
    urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None), urllib.error.URLError("offline"),
    TimeoutError(), b"<html>Back soon</html>", [], [{"status": "Limit exceeded."}]])
def test_worth_trying_again(answer):
    with pytest.raises(WikiTreeUnavailable):
        api(answer).person("Sample-1")


def test_people_and_merged_profiles():
    w = api([{"status": "", "resultByKey": {"1": {"Id": 1}, "2": {"Id": 2, "status": "Redirected to 9/Sample-9"},
                                             "3": {"Id": None, "status": "Invalid profile"}, "4": {"Id": 4}},
              "people": {"1": {"Id": 1, "Name": "Sample-1"}, "9": {"Id": 9, "Name": "Sample-9", "redirectedFrom": 2},
                         "-1": {"Id": -1, "Father": 0, "Spouses": []}}}])     # 4 is private
    rows, moved = w.people([1, 2, 3, 4])
    assert [r["id"] for r in rows] == [1, 9] and moved == {2: 9}
    assert w.asked[0]["keys"] == "1,2,3,4"


# ---- signing in --------------------------------------------------------------------------------

IN = {"clientLogin": {"result": "Success", "userid": 7, "username": "De Sample-7"}}
STILL = {"clientLogin": {"checkLogin": 7, "result": "ok"}}
OUT = {"clientLogin": {"checkLogin": 7, "result": "error"}}
NOBODY = [{"status": "", "resultByKey": {}, "people": []}]


def test_signing_in():
    w = api((IN, ["session=abc; path=/; secure; HttpOnly", "old=deleted; Max-Age=0"]), STILL, NOBODY, OUT, NOBODY)
    assert w.sign_in("code", {"old": "1", "token": "t"}) == {"id": 7, "wikitree_id": "De_Sample-7"}
    w.people([1])
    assert (w.asked[0]["action"], w.asked[0]["authcode"]) == ("clientLogin", "code")
    assert [q["cookie"] for q in w.asked] == ["old=1; token=t", "token=t; session=abc", "token=t; session=abc"]
    assert not w.still_in() and w.member is None        # it ran out
    w.people([1])
    assert w.asked[-1]["cookie"] is None


@pytest.mark.parametrize("answers", [[{"clientLogin": {"result": "Illegal"}}], [IN, OUT]])
def test_a_login_that_does_not_hold(answers):
    w = api(*answers)
    with pytest.raises(NotSignedIn):
        w.sign_in("code", {})
    assert w.member is None


def test_signing_in_through_the_api():
    tree = FakeTree()
    app = create_app(settings(), tree)
    app.state.sync.wikitree = api(IN, STILL)
    c = TestClient(app, base_url="http://localhost")
    assert c.get("/wikitree").json()["signed_in"] is None
    assert c.post("/wikitree/family").status_code == 409
    assert c.post("/wikitree/session", json={"cookies": {}}).status_code == 400
    assert c.post("/wikitree/session", json={"authcode": "code"}).json() == {"signed_in": "De_Sample-7"}
    s = c.get("/wikitree").json()
    assert s["signed_in"] == "De_Sample-7" and s["sign_in_url"].endswith("&returnURL=")
    c.post("/tree-private", params={"last_name_birth": "Sample", "is_living": "true"})
    assert c.post("/wikitree/family", params={"already": "Sample-0001"}).json()["reason"] == "signed_in"
    assert [j["wikitree_id"] for j in tree.jobs] == ["De_Sample-7"]
    assert "De_Sample-7" in c.get("/tree-private").text
    assert c.delete("/wikitree/session").json() == {"signed_in": None}


# ---- which changes ask for a fetch -------------------------------------------------------------


@pytest.fixture
def jobs():
    tree = FakeTree()
    c = TestClient(create_app(settings(), tree), base_url="http://localhost")     # not entered, so the worker doesn't run
    return c, lambda: [(j["kind"], j["wikitree_id"], j["reason"]) for j in getattr(tree, "jobs", [])]


def test_adding_someone_who_has_died(jobs):
    c, asked = jobs
    c.post("/tree-private", params={"wikitree_id": "Sample-412", "is_living": "false"})
    assert asked() == [("ancestors", "Sample-412", "added")]


def test_the_living_and_made_up_ids_are_never_asked_about(jobs):
    c, asked = jobs
    c.post("/tree-private", params={"wikitree_id": "Sample-412", "is_living": "true"})
    c.post("/tree-private", params={"last_name_birth": "Sample", "is_living": "false"})
    c.patch("/tree-private/Sample-412", params={"given_names": "Sam"})
    assert asked() == []
    assert c.post("/people/Sample-412/wikitree").status_code == 400
    assert c.post("/people/Sample-0001/wikitree").status_code == 400
    c.patch("/tree-private/Sample-412", params={"is_living": "false"})
    c.post("/tree-private/Sample-0001/rename", params={"new_id": "Sample-413"})
    assert asked() == [("ancestors", "Sample-412", "added"), ("ancestors", "Sample-413", "added")]


def test_the_buttons(jobs):
    c, asked = jobs
    assert c.post("/wikitree/refresh").status_code == 202
    assert c.post("/people/Parent-1/wikitree").json()["kind"] == "ancestors"
    assert asked() == [("refresh", None, "button"), ("ancestors", "Parent-1", "button")]
    assert c.get("/wikitree").json()["on"] is True


def test_turned_off():
    tree = FakeTree()
    c = TestClient(create_app(settings(wikitree_url=""), tree), base_url="http://localhost")
    assert c.post("/tree-private", params={"wikitree_id": "Sample-412", "is_living": "false"}).status_code == 201
    assert c.post("/wikitree/refresh").status_code == 409
    assert not hasattr(tree, "jobs") and c.get("/wikitree").json()["on"] is False
