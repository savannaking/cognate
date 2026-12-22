"""The web app's endpoints: people as one tree (search, summaries, pedigrees), JSON on
request, and the segment upload."""
from dna_api.pedigree import walk

JSON = {"accept": "application/json"}


# ---- JSON on request ---------------------------------------------------------------------

def test_csv_by_default_json_on_request(client):
    assert client.get("/kits/all").headers["content-type"].startswith("text/csv")
    rows = client.get("/kits/all", headers=JSON).json()
    assert "A100001" in {r["ged_id"] for r in rows}
    assert all(isinstance(v, str) for r in rows for v in r.values())


def test_errors_stay_problem_json(client):
    r = client.get("/people/Nobody-1", headers=JSON)
    assert r.status_code == 404 and r.json()["title"] == "Person not found"


def test_plan_comparisons_as_json(client):
    out = client.get("/comparisons/plan?tag=paternal", headers=JSON).json()
    assert out["tag"] == "Paternal" and out["kits"] and out["runs"][0]["run"] == 1
    assert out["missing_pairs"] == sum(r["new_pairs"] for r in out["runs"])
    assert client.get("/comparisons/plan?tag=paternal").text.startswith("kits (")


# ---- search and summaries ------------------------------------------------------------------

def test_search_finds_wikitree_and_private_people(client):
    rows = client.get("/people/search?surname=parent", headers=JSON).json()
    assert [r["wikitree_id"] for r in rows] == ["Parent-1", "Parent-2"]
    rows = client.get("/people/search?surname=Test*&given=tess", headers=JSON).json()
    assert [(r["wikitree_id"], r["private"], r["ged_ids"]) for r in rows] == [("Tester-1", "yes", "A100001")]


def test_search_prefix_needs_two_letters(client):
    assert client.get("/people/search?surname=T*").status_code == 400
    assert client.get("/people/search?surname=T*x").status_code == 400


def test_get_people_keeps_order_and_drops_unknown(client):
    rows = client.get("/people?ids=Parent-2;Nobody-1,Tester-1", headers=JSON).json()
    assert [r["wikitree_id"] for r in rows] == ["Parent-2", "Tester-1"]
    assert rows[1]["father"] == "Parent-1" and rows[1]["is_living"] == "yes"


# ---- pedigrees -------------------------------------------------------------------------------

def test_pedigree_numbers_places_as_an_ahnentafel(client):
    rows = client.get("/people/tester-3/pedigree?generations=4", headers=JSON).json()
    assert [(r["n"], r["generation"], r["wikitree_id"]) for r in rows] == [
        ("1", "0", "Tester-3"), ("2", "1", "Tester-1"), ("4", "2", "Parent-1"),
        ("5", "2", "Parent-2"), ("8", "3", "Ancestor-1")]
    assert rows[0]["ged_ids"] == "C300003" and rows[3]["given_names"] == "Pam"
    two = client.get("/people/Tester-3/pedigree?generations=2", headers=JSON).json()
    assert [r["n"] for r in two] == ["1", "2"]


def test_pedigree_of_nobody_is_404(client):
    assert client.get("/people/Nobody-1/pedigree").status_code == 404


def test_walk_counts_an_ancestor_in_several_places():
    # first cousins married: Kid's grandparents on both sides share the parents Gp / Gm
    parents = {"Kid-1": ("Dad-1", "Mom-1"), "Dad-1": ("Gp-2", ""), "Mom-1": ("", "Gm-3"),
               "Gp-2": ("Gp-1", "Gm-1"), "Gm-3": ("Gp-1", "Gm-1")}
    places = walk(parents, "Kid-1", 5)
    assert [w for _, _, w in places].count("Gp-1") == 2
    assert {(8, 3, "Gp-1"), (9, 3, "Gm-1"), (14, 3, "Gp-1"), (15, 3, "Gm-1")} <= set(places)


# ---- segment upload ------------------------------------------------------------------------

SEGS = ("PrimaryKit,MatchedKit,chr,Start,End,Segment cM,SNPs\n"
        "A100001,B200002,1,1000,5000000,12.5,1500\n")


def test_segment_upload_dry_run_then_import(client, tree):
    r = client.post("/segments/import?kits=A100001,B200002,C300003&dry_run=true", content=SEGS)
    assert r.status_code == 200 and r.json()["dry_run"]
    assert not getattr(tree, "scripts", [])
    r = client.post("/segments/import?kits=A100001,B200002,C300003", content=SEGS.encode("utf-8-sig"))
    out = r.json()
    assert r.status_code == 200 and "dry_run" not in out and len(tree.scripts) == 1
    assert {p["pair"]: p["action"] for p in out["pairs"]} == {
        "A100001 - B200002": "segments added", "A100001 - C300003": "no match recorded"}


def test_segment_upload_refuses_a_wrong_first_kit(client, tree):
    r = client.post("/segments/import?kits=B200002,A100001", content=SEGS)
    assert r.status_code == 400 and "first kit" in r.json()["detail"]
    assert not getattr(tree, "scripts", [])
