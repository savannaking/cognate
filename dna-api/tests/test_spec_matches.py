"""The routes in dna_api/app.py must match openapi.yaml, the hand-written contract."""
import yaml
from fastapi.openapi.utils import get_openapi
from fastapi.testclient import TestClient
from openapi_spec_validator import validate

from dna_api.app import SPEC_PATH, create_app
from conftest import FakeTree, settings

SPEC = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))
APP = create_app(settings(), FakeTree())
GEN = get_openapi(title="x", version="x", routes=APP.routes)


def resolve(p):
    return SPEC["components"]["parameters"][p["$ref"].rsplit("/", 1)[1]] if "$ref" in p else p


def resolve_schema(s):
    return SPEC["components"]["schemas"][s["$ref"].rsplit("/", 1)[1]] if "$ref" in s else s


def find_pattern(schema):
    if "pattern" in schema:
        return schema["pattern"]
    return next((x["pattern"] for x in schema.get("anyOf", []) if "pattern" in x), None)


def operations(doc):
    return {(path, m): op for path, ops in doc["paths"].items() for m, op in ops.items()}


def test_spec_is_valid_openapi():
    validate(SPEC)


def test_same_operations():
    assert {k: v["operationId"] for k, v in operations(SPEC).items()} == \
           {k: v["operationId"] for k, v in operations(GEN).items()}


def test_same_parameters():
    gen = operations(GEN)
    for key, op in operations(SPEC).items():
        want = {(p["name"], p["in"]): (p.get("required", False), resolve_schema(p["schema"]).get("pattern"))
                for p in map(resolve, op.get("parameters", []))}
        got = {(p["name"], p["in"]): (p.get("required", False), find_pattern(p["schema"]))
               for p in gen[key].get("parameters", [])}
        assert got == want, key


def test_openapi_json_serves_the_contract():
    assert TestClient(APP, base_url="http://localhost").get("/openapi.json").json() == SPEC
