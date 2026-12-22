"""Requests that a web page could send are refused; tree-app's and other programs' are not."""
import pytest
from fastapi.testclient import TestClient

from dna_api.app import create_app
from conftest import FakeTree, settings


def client(base_url="http://localhost:8010", **kw):
    return TestClient(create_app(settings(**kw), FakeTree()), base_url=base_url)


@pytest.mark.parametrize("base", ["http://localhost:8010", "http://127.0.0.1:51234", "http://[::1]:8010"])
def test_this_computers_names(base):
    assert client(base).get("/tags").status_code == 200


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8010", "localhost.evil.example",
                                  "127.0.0.1.evil.example", "localhost@evil.example", "[", "", "api:8010"])
def test_any_other_name_is_refused(host):
    r = client().get("/tags", headers={"host": host})
    assert r.status_code == 403
    assert r.json()["title"] == "Refused"


def test_a_name_that_was_allowed():
    c = client(hosts=frozenset({"api"}))
    assert c.get("/tags", headers={"host": "api:8010"}).status_code == 200
    assert c.get("/tags").status_code == 200


@pytest.mark.parametrize("headers", [
    {"origin": "http://evil.example"}, {"origin": "null"}, {"origin": "http://localhost:3110"},
    {"origin": "https://localhost:8010"}, {"sec-fetch-site": "cross-site"}, {"sec-fetch-site": "same-site"}])
def test_other_pages_are_refused_and_change_nothing(headers):
    tree = FakeTree()
    before = len(tree.private)
    c = TestClient(create_app(settings(), tree), base_url="http://localhost:8010")
    r = c.post("/tree-private?given_names=Tess&last_name_birth=Tester", headers=headers)
    assert r.status_code == 403
    assert len(tree.private) == before


def test_its_own_page():
    assert client().get("/tags", headers={"origin": "http://localhost:8010", "sec-fetch-site": "same-origin"}).status_code == 200


def test_the_secret():
    c = client(secret="s3cret")
    assert c.get("/tags").status_code == 403
    assert c.get("/openapi.json").status_code == 403
    assert c.get("/tags", headers={"x-cognate-secret": "wrong"}).status_code == 403
    assert c.get("/tags", headers={"x-cognate-secret": "s3cret"}).status_code == 200
