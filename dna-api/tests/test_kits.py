import csv
import io

import yaml
from jsonschema import Draft202012Validator

from dna_api.app import SPEC_PATH

SPEC = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))


def schema_ok(instance, ref):
    Draft202012Validator({"$ref": ref, "components": SPEC["components"]}).validate(instance)


COLUMNS = ["kit_id", "site", "managed", "ged_id", "first_name", "surname", "suffix", "wikitree_id",
           "y_haplogroup", "mt_haplogroup", "tags"]
# getKit (and addKit / updateKit) give every stored field, and the person's name, sex and tags
DETAIL = ["kit_id", "site", "managed", "ged_id", "first_name", "surname", "suffix", "sex",
          "wikitree_id", "ancestry_id", "ftdna_kit", "mh_id", "y_haplogroup", "mt_haplogroup", "tags",
          "notes"]


def kits(resp):
    """The CSV body as a list of row dicts, after checking the status, type and header."""
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("text/csv")
    assert resp.text.splitlines()[0] in (",".join(COLUMNS), ",".join(DETAIL))
    return list(csv.DictReader(io.StringIO(resp.text)))


def ids(resp):
    return [k["ged_id"] for k in kits(resp)]


# ---- API ---------------------------------------------------------------------------------

def test_all_kits(client):
    assert sorted(ids(client.get("/kits/all"))) == ["A100001", "B200002", "C300003", "E500005", "GX7000007"]


def test_get_kit_case_insensitive(client):
    r = client.get("/kits/a100001")
    assert r.text.splitlines() == [",".join(DETAIL),
                                   '1,GEDmatch,,A100001,Tess,Tester,,F,Tester-1,,,,,,Paternal,"On GEDmatch as ""TessT"". a note"']


def test_a_kits_name_and_sex_are_its_persons(client):
    [k] = kits(client.get("/kits/gx7000007"))
    assert (k["wikitree_id"], k["first_name"], k["surname"], k["sex"]) == ("Unknown-0001", "Gus", "Gedmatch", "M")
    client.patch("/tree-private/Unknown-0001", params={"given_names": "Gustave"})
    assert kits(client.get("/kits/gx7000007"))[0]["first_name"] == "Gustave"
    # a WikiTree person's, likewise
    [k] = kits(client.get("/kits/E500005"))
    assert (k["first_name"], k["surname"], k["sex"]) == ("Ivy Mae", "Indb", "F")


def test_no_matches_is_just_the_header(client):
    assert client.get("/kits/all?tag=Maternal").text.splitlines() == [",".join(COLUMNS)]


def test_csv_quotes_commas_and_joins_tags(tree, client):
    client.post("/tree-private", params={"wikitree_id": "Tester-5", "given_names": "Jo, Jr",
                                         "last_name_birth": "Comma"})
    tree.rows.append({"kit_id": 6, "site": "GEDmatch", "ged_id": "F600006", "wikitree_id": "Tester-5",
                      "notes": 'On GEDmatch as "Jo, JJ Comma".'})
    client.patch("/people/Tester-5/tags", params={"add_tags": "Paternal;Maternal"})
    [k] = kits(client.get("/kits/f600006"))
    assert (k["first_name"], k["notes"], k["tags"]) == ("Jo, Jr", 'On GEDmatch as "Jo, JJ Comma".', "Maternal;Paternal")


def test_descendant_of_follows_private_and_db_links(client):
    # Tester-1 via Parent-1 (db); Tester-2 via a private father;
    # Tester-3 via Tester-1 (private only); Indb-4 via Parent-1 (db)
    want = ["A100001", "B200002", "C300003", "E500005"]
    assert sorted(ids(client.get("/kits/all?descendant_of=Ancestor-1"))) == want
    assert sorted(ids(client.get("/kits/all?descendant_of=ancestor-1"))) == want


def test_descendant_of_follows_a_parent_override(client):
    assert ids(client.get("/kits/all?descendant_of=Stranger-9")) == []
    # Parent-2 has no parents in the WikiTree data; an override makes Stranger-9 her father
    assert client.put("/tree-overrides/Parent-2", params={"father": "Stranger-9"}).status_code == 200
    assert sorted(ids(client.get("/kits/all?descendant_of=Stranger-9"))) ==            sorted(ids(client.get("/kits/all?descendant_of=Parent-2")))
    assert ids(client.get("/kits/all?descendant_of=Stranger-9"))


def test_descendant_of_excludes_self(client):
    assert ids(client.get("/kits/all?descendant_of=Tester-1")) == ["C300003"]


def test_descendant_of_known_person_without_tested_descendants(client):
    assert ids(client.get("/kits/all?descendant_of=Stranger-9")) == []
    assert ids(client.get("/kits/all?descendant_of=stranger-9")) == []


def test_descendant_of_unknown_is_404(client):
    r = client.get("/kits/all?descendant_of=Nobody-1")
    assert r.status_code == 404
    assert r.headers["content-type"] == "application/problem+json"
    schema_ok(r.json(), "#/components/schemas/Problem")
    assert "Nobody-1" in r.json()["detail"]


def test_filters(client):
    assert ids(client.get("/kits/all?first_name=mae")) == ["E500005"]
    assert ids(client.get("/kits/all?first_name=ivy%20mae")) == ["E500005"]
    assert ids(client.get("/kits/all?surname=TESTER")) == ["A100001"]
    assert ids(client.get("/kits/all?notes=BOB2")) == ["B200002"]    # names are in the notes
    assert ids(client.get("/kits/all?site=gedmatch")) == ids(client.get("/kits/all"))
    assert ids(client.get("/kits/all?site=none")) == []
    assert ids(client.get("/kits/all?wikitree_id=tester-3")) == ["C300003"]
    assert len(ids(client.get("/kits/all?tag=paternal"))) == 5
    assert ids(client.get("/kits/all?tag=Maternal")) == []


def test_filters_combine_with_and(client):
    assert ids(client.get("/kits/all?descendant_of=Ancestor-1&surname=Tester")) == ["A100001"]


def test_bad_parameters_are_400_problems(client):
    r = client.get("/kits/ABC-123")
    assert r.status_code == 400
    assert r.json()["detail"].startswith("kit must be a GEDmatch kit number")
    r = client.get("/kits/all?descendant_of=nonsense")
    assert r.status_code == 400
    assert "like Example-101" in r.json()["detail"]


def test_unknown_kit_is_404(client):
    r = client.get("/kits/ZZ999999")
    assert r.status_code == 404
    assert r.json()["title"] == "Kit not found"


def test_database_down_is_503(tree, client):
    tree.down = True
    r = client.get("/kits/all")
    assert r.status_code == 503
    schema_ok(r.json(), "#/components/schemas/Problem")


def test_kit_changes_show_up_straight_away(tree, client):
    assert ids(client.get("/kits/all?descendant_of=Tester-1")) == ["C300003"]
    client.post("/tree-private", params={"wikitree_id": "Tester-5", "father": "Tester-3"})
    client.patch("/kits/GX7000007", params={"wikitree_id": "Tester-5"})
    assert ids(client.get("/kits/all?descendant_of=Tester-1")) == ["C300003", "GX7000007"]



def test_kit_not_on_gedmatch(client):
    r = client.post("/kits", params={"wikitree_id": "tester-2", "site": "23andme"})
    assert r.status_code == 201, r.text
    [k] = list(csv.DictReader(io.StringIO(r.text)))
    assert (k["kit_id"], k["site"], k["ged_id"], k["tags"], k["wikitree_id"]) == ("6", "23andMe", "", "Paternal", "Tester-2")
    assert kits(client.get("/kits/6"))[0]["surname"] == "Two"
    assert "6" in [r["kit_id"] for r in kits(client.get("/kits/all?tag=Paternal"))]   # the person's tag
    # a 23andMe kit's comparisons are stored (from its saved comparison page); an FTDNA kit's aren't
    assert client.get("/kits/6/matches").status_code == 200
    r = client.post("/kits", params={"wikitree_id": "tester-2", "site": "FTDNA"})
    ft = list(csv.DictReader(io.StringIO(r.text)))[0]["kit_id"]
    assert client.get(f"/kits/{ft}/matches").json()["title"] == "No comparisons on this site"
    # a kit belongs to a person, who is entered first
    assert client.post("/kits", params={"site": "FTDNA"}).status_code == 400
    assert client.post("/kits", params={"site": "FTDNA", "wikitree_id": "Nobody-1"}).status_code == 404
    assert client.post("/kits", params={"site": "Nebula", "wikitree_id": "Tester-2"}).status_code == 400
    # a 23andMe kit has no GEDmatch number: the upload is a GEDmatch kit of its own
    r = client.patch("/kits/6", params={"ged_id": "hx1234567"})
    assert r.status_code == 400 and "can't have ged_id" in r.json()["detail"]
    r = client.post("/kits", params={"wikitree_id": "Tester-2", "ged_id": "hx1234567"})
    assert r.status_code == 201, r.text
    [k] = list(csv.DictReader(io.StringIO(r.text)))
    assert (k["site"], k["ged_id"]) == ("GEDmatch", "HX1234567")
    assert client.post("/kits", params={"wikitree_id": "Tester-2", "site": "GEDmatch"}).status_code == 400
    assert client.patch("/kits/HX1234567", params={"ged_id": "A100001"}).status_code == 409
    assert client.patch("/kits/HX1234567", params={"clear": "ged_id"}).status_code == 400


def test_each_site_keeps_its_own_fields(client):
    r = client.post("/kits", params={"wikitree_id": "Tester-2", "site": "Ancestry",
                                     "ancestry_id": "0000ABCD-0000-4000-8000-000000000001", "notes": "listed as Bob"})
    assert r.status_code == 201, r.text
    [k] = list(csv.DictReader(io.StringIO(r.text)))
    assert (k["site"], k["ancestry_id"], k["notes"]) == ("Ancestry", "0000abcd-0000-4000-8000-000000000001", "listed as Bob")
    r = client.post("/kits", params={"wikitree_id": "Tester-2", "site": "Ancestry", "y_haplogroup": "I1"})
    assert r.status_code == 400 and "can't have y_haplogroup" in r.json()["detail"]
    r = client.post("/kits", params={"wikitree_id": "Tester-2", "site": "MyHeritage", "ancestry_id": "x"})
    assert r.status_code == 400
    r = client.post("/kits", params={"wikitree_id": "Tester-2", "site": "FTDNA", "ftdna_kit": "123456",
                                     "y_haplogroup": "I-M253"})
    assert r.status_code == 201, r.text
    [k] = list(csv.DictReader(io.StringIO(r.text)))
    assert (k["site"], k["ftdna_kit"], k["y_haplogroup"]) == ("FTDNA", "123456", "I-M253")
    r = client.patch("/kits/A100001", params={"notes": "n"})
    assert r.status_code == 200, r.text
    r = client.patch(f"/kits/{k['kit_id']}", params={"ged_id": "F600006"})
    assert r.status_code == 400


def test_every_new_kit_is_on_a_site(client):
    r = client.post("/kits", params={"wikitree_id": "Tester-3", "y_haplogroup": "I-M253"})
    assert r.status_code == 400 and "site is required" in r.json()["detail"]
    # haplogroups are on 23andMe and FTDNA kits
    r = client.post("/kits", params={"wikitree_id": "Tester-3", "site": "23andMe",
                                     "y_haplogroup": "I-M253", "mt_haplogroup": "H3a1"})
    assert r.status_code == 201, r.text
    [k] = list(csv.DictReader(io.StringIO(r.text)))
    assert (k["site"], k["y_haplogroup"], k["mt_haplogroup"]) == ("23andMe", "I-M253", "H3a1")
    [k] = kits(client.patch(f"/kits/{k['kit_id']}", params={"clear": "y_haplogroup"}))
    assert (k["y_haplogroup"], k["mt_haplogroup"]) == ("", "H3a1")
    # GEDmatch and MyHeritage kits don't hold haplogroups
    assert client.patch("/kits/C300003", params={"y_haplogroup": "I1"}).status_code == 400
    r = client.post("/kits", params={"wikitree_id": "Tester-3", "site": "MyHeritage", "mt_haplogroup": "H"})
    assert r.status_code == 400 and "can't have mt_haplogroup" in r.json()["detail"]


def test_a_myheritage_kit_keeps_its_id(client):
    r = client.post("/kits", params={"wikitree_id": "Tester-3", "site": "myheritage", "mh_id": "D-1234ABCD"})
    assert r.status_code == 201, r.text
    [k] = list(csv.DictReader(io.StringIO(r.text)))
    assert (k["site"], k["mh_id"]) == ("MyHeritage", "D-1234ABCD")
    [k] = kits(client.patch(f"/kits/{k['kit_id']}", params={"clear": "mh_id"}))
    assert k["mh_id"] == ""
    r = client.post("/kits", params={"wikitree_id": "Tester-3", "site": "FTDNA", "mh_id": "x"})
    assert r.status_code == 400


def test_a_kit_left_with_no_site_can_only_be_deleted(tree, client):
    from dna_api.tree import KIT_FIELDS
    tree.rows.append({"kit_id": 9, "site": None, "wikitree_id": "Tester-3"}
                     | {f: None for f in KIT_FIELDS})
    [k] = kits(client.get("/kits/all?wikitree_id=Tester-3&site=none"))
    assert k["kit_id"] == "9"
    r = client.patch("/kits/9", params={"notes": "Ancestry, I think"})
    assert r.status_code == 400 and "add it again on that site" in r.json()["detail"]
    r = client.delete("/kits/9")
    assert r.status_code == 200 and r.json() == {"deleted": 9, "site": "", "wikitree_id": "Tester-3"}


def test_no_y_haplogroup_on_a_womans_kit(client):
    r = client.post("/kits", params={"wikitree_id": "Tester-1", "site": "23andMe", "y_haplogroup": "I"})
    assert r.status_code == 400 and "female" in r.json()["detail"]
    r = client.post("/kits", params={"wikitree_id": "Indb-4", "site": "FTDNA", "y_haplogroup": "I"})
    assert r.status_code == 400 and "female" in r.json()["detail"]
    # nor moving a kit with one onto a woman
    r = client.post("/kits", params={"wikitree_id": "Tester-3", "site": "FTDNA", "y_haplogroup": "I-M253"})
    kit = list(csv.DictReader(io.StringIO(r.text)))[0]["kit_id"]
    assert client.patch(f"/kits/{kit}", params={"wikitree_id": "Tester-1"}).status_code == 400


def test_a_kit_always_has_a_person(client):
    r = client.patch("/kits/A100001", params={"clear": "wikitree_id"})
    assert r.status_code == 400 and "always belongs to a person" in r.json()["detail"]
    r = client.patch("/kits/A100001", params={"clear": "surname"})
    assert r.status_code == 400 and "the person's" in r.json()["detail"]
    client.patch("/people/Unknown-0001/tags", params={"add_tags": "Maternal"})
    [k] = kits(client.patch("/kits/GX7000007", params={"wikitree_id": "Tester-2"}))
    assert (k["wikitree_id"], k["first_name"]) == ("Tester-2", "Bobby")
    assert k["tags"] == "Maternal;Paternal"         # the person the kit left passed their tags on


def test_tags_lists_every_label_with_its_people_count(tree, client):
    r = client.patch("/people/tester-1/tags", params={"add_tags": "Research;paternal"})
    assert r.text.splitlines() == ["wikitree_id,tags", "Tester-1,Paternal;Research"]
    tree.unused_tags = ["Maternal"]
    assert client.get("/tags").text.splitlines() == ["tag,people", "Maternal,0", "Paternal,5", "Research,1"]
    assert client.get("/tags", headers={"Accept": "application/json"}).json()[0] == {"tag": "Maternal", "people": "0"}
    r = client.patch("/people/Tester-1/tags", params={"remove_tags": "research"})
    assert r.text.splitlines() == ["wikitree_id,tags", "Tester-1,Paternal"]
    assert client.patch("/people/Nobody-1/tags", params={"add_tags": "X"}).status_code == 404
    # a person's tags are on all their kits, and in getPerson
    assert "Paternal" in client.get("/people/Tester-1").text


def test_delete_a_kit_but_not_a_gedmatch_one(client):
    r = client.post("/kits", params={"wikitree_id": "Tester-3", "site": "23andMe", "mt_haplogroup": "H3a1"})
    kit = list(csv.DictReader(io.StringIO(r.text)))[0]["kit_id"]
    r = client.delete(f"/kits/{kit}")
    assert r.status_code == 200 and r.json() == {"deleted": int(kit), "site": "23andMe", "wikitree_id": "Tester-3"}
    assert client.get(f"/kits/{kit}").status_code == 404
    r = client.delete("/kits/A100001")
    assert r.status_code == 409 and "matches and segments" in r.json()["detail"]
    assert client.get("/kits/A100001").status_code == 200
