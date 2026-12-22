"""Endpoints that replace hand-written SQL: getPerson, matches and
segments, and editing kits one at a time."""
import csv
import io

from dna_api.matches import merge_overlaps, plan_runs


def rows(resp, status=200):
    assert resp.status_code == status, resp.text
    assert resp.headers["content-type"].startswith("text/csv")
    return list(csv.DictReader(io.StringIO(resp.text)))


def problem(resp, status):
    assert resp.status_code == status, resp.text
    assert resp.headers["content-type"] == "application/problem+json"
    return resp.json()["detail"]


def test_get_person_from_wikitree(client):
    [p] = rows(client.get("/people/parent-1"))
    assert (p["wikitree_id"], p["private"], p["sex"], p["father"]) == ("Parent-1", "no", "M", "Ancestor-1")
    assert p["children"] == "Indb-4;Tester-1"
    assert p["birth_date"] == "1900-01-02"


def test_get_person_private_with_kits_and_haplogroups(client):
    rows(client.post("/kits", params={"wikitree_id": "Tester-1", "site": "23andMe", "mt_haplogroup": "H1a"}), 201)
    rows(client.post("/kits", params={"wikitree_id": "Tester-1", "site": "FTDNA", "mt_haplogroup": "H1a"}), 201)
    [p] = rows(client.get("/people/Tester-1"))
    assert (p["private"], p["placeholder"], p["ged_ids"], p["haplogroups"]) == ("yes", "no", "A100001", "mt:H1a")
    assert p["kits"] == "A100001 (GEDmatch);6 (23andMe);7 (FTDNA)"
    assert p["tags"] == "Paternal"
    assert "possible_haplogroups" not in p
    assert p["children"] == "Tester-3"
    [p] = rows(client.get("/people/two-0001"))
    assert p["placeholder"] == "yes"


def test_get_person_not_found(client):
    assert "Check the spelling" in problem(client.get("/people/Nobody-1"), 404)


# ---- matches and segments -----------------------------------------------------------------

def test_overlapping_reports_are_merged():
    segs = [[1, 100, 200, 10.0, 500], [1, 150, 250, 12.0, None], [1, 300, 400, 5.0, 100],
            [2, 100, 200, 7.0, 50]]
    assert merge_overlaps(segs) == [[1, 100, 250, 12.0, 500], [1, 300, 400, 5.0, 100],
                                    [2, 100, 200, 7.0, 50]]


def test_kit_matches(tree, client):
    tree.matches = {
        ("A100001", "B200002"): {"total_cm": 42.5,
                                 "segs": [[1, 100, 200, 10.0, 500], [1, 150, 250, 12.0, 600],
                                          [5, 1, 9, 30.5, 900], [23, 1, 5, 8.0, 100]]},
        ("A100001", "C300003"): {"total_cm": 0, "segs": []},
        ("A100001", "E500005"): {"total_cm": 55.0, "segs": []},
        ("B200002", "C300003"): {"total_cm": 0, "segs": []},
    }
    got = rows(client.get("/kits/a100001/matches"))
    assert [(r["ged_id"], r["result"], r["total_cm"]) for r in got] == [
        ("E500005", "matrix total", "55.0"), ("B200002", "segments", "42.5"), ("C300003", "no match", "0")]
    b = got[1]
    assert (b["longest_cm"], b["segments"], b["x_cm"], b["wikitree_id"]) == ("30.5", "2", "8.0", "Tester-2")
    assert [r["ged_id"] for r in rows(client.get("/kits/A100001/matches?tag=nope"))] == []

    segs = rows(client.get("/kits/b200002/matches/A100001"))
    assert [(s["chromosome"], s["start_pos"], s["end_pos"], s["cm"]) for s in segs] == [
        ("1", "100", "250", "12.0"), ("5", "1", "9", "30.5"), ("23", "1", "5", "8.0")]
    assert "not been compared" in problem(client.get("/kits/B200002/matches/E500005"), 404)
    assert problem(client.get("/kits/Z999/matches"), 404).startswith("No kit")


def test_plan_runs_greedy():
    # a star around H plus one pair elsewhere: H first, then one more run
    kits = ["H", "A", "B", "C", "D"]
    settled = {("A", "B"), ("A", "C"), ("B", "C"), ("B", "D"), ("C", "D")}
    assert plan_runs(kits, settled) == (["H", "A", "B", "C", "D"], [("H", 4), ("A", 1)])
    every = {(a, b) for a in kits for b in kits if a < b}
    assert plan_runs(kits, every) == ([], [])


def test_plan_comparisons(tree, client):
    tree.matches = {
        ("A100001", "B200002"): {"total_cm": 10.0, "segs": [[1, 1, 9, 10.0, 500]]},
        ("A100001", "C300003"): {"total_cm": 0, "segs": []},
        ("A100001", "E500005"): {"total_cm": 55.0, "segs": []},   # total only
        ("B200002", "C300003"): {"total_cm": 0, "segs": []},
    }
    r = client.get("/comparisons/plan?tag=paternal")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    assert r.text.splitlines() == [
        "kits (5): E500005,GX7000007,A100001,B200002,C300003",
        "",
        "run\tfirst\tnew pairs\twho",
        "1\tE500005\t4\tIvy Mae Indb (Indb-4)",
        "2\tGX7000007\t3\tGus Gedmatch (Unknown-0001)",
        "",
        "7 pairs still to compare among the 5 Paternal kits.",
    ]
    assert "No GEDmatch kit's person is tagged 'nope'" in problem(client.get("/comparisons/plan?tag=nope"), 404)
    assert client.get("/comparisons/plan").status_code == 400

    ids = ["A100001", "B200002", "C300003", "E500005", "GX7000007"]
    tree.matches = {(a, b): {"total_cm": 0, "segs": []}
                    for a in ids for b in ids if a < b}
    assert client.get("/comparisons/plan?tag=Paternal").text == \
        "All 10 pairs among the 5 Paternal kits are compared.\n"


# ---- editing kits ---------------------------------------------------------------------------

def test_add_kit_placed_and_tagged(client):
    [k] = rows(client.post("/kits", params={"ged_id": "ab1234567", "wikitree_id": "tester-3",
                                            "notes": 'On GEDmatch as "T3".'}), 201)
    assert (k["ged_id"], k["wikitree_id"], k["site"], k["tags"]) == \
           ("AB1234567", "Tester-3", "GEDmatch", "Paternal")
    found = {r["ged_id"]: r for r in rows(client.get("/kits/all?wikitree_id=Tester-3"))}
    assert found["AB1234567"]["site"] == "GEDmatch"
    assert "already in the system" in problem(client.post("/kits", params={
        "ged_id": "AB1234567", "wikitree_id": "Tester-3"}), 409)
    assert "does not look like" in problem(client.post("/kits", params={
        "ged_id": "XYZ", "wikitree_id": "Tester-3"}), 400)


def test_update_kit_fields_tags_and_placement(client):
    [k] = rows(client.patch("/kits/A100001", params={"clear": "notes"}))
    assert (k["tags"], k["notes"]) == ("Paternal", "")
    rows(client.patch("/people/Tester-1/tags", params={"add_tags": "Maternal", "remove_tags": "paternal"}))
    assert rows(client.get("/kits/A100001"))[0]["tags"] == "Maternal"
    [k] = rows(client.patch("/kits/A100001", params={"wikitree_id": "Tester-3"}))
    assert (k["wikitree_id"], k["first_name"]) == ("Tester-3", "")
    [k] = rows(client.patch("/kits/A100001", params={"wikitree_id": "Tester-1"}))
    assert (k["wikitree_id"], k["first_name"]) == ("Tester-1", "Tess")


def test_kit_ancestry_id(client):
    [k] = rows(client.post("/kits", params={"wikitree_id": "Tester-1", "site": "ancestry",
                                            "ancestry_id": "0000ABCD-0000-4000-8000-000000000001"}), 201)
    assert (k["site"], k["ancestry_id"]) == ("Ancestry", "0000abcd-0000-4000-8000-000000000001")
    kit = k["kit_id"]
    assert "must be a UUID" in problem(client.patch(f"/kits/{kit}", params={"ancestry_id": "0000ABCD"}), 400)
    [k] = rows(client.patch(f"/kits/{kit}", params={"clear": "ancestry_id"}))
    assert k["ancestry_id"] == ""
    assert "can't have ancestry_id" in problem(client.patch("/kits/A100001", params={"ancestry_id": kit}), 400)


def test_update_kit_rejections(client):
    assert "not there" in problem(client.patch("/kits/A100001", params={"clear": "tags"}), 400)
    assert "also cleared" in problem(client.patch("/kits/A100001", params={"notes": "x", "clear": "notes"}), 400)
    assert problem(client.patch("/kits/A100001", params={"wikitree_id": "Nobody-1"}), 404)


def test_every_sql_template_fills_in():
    """Each query is a str.format template; a stray brace in the SQL would only fail live."""
    import string
    from dna_api import tree
    for name in dir(tree):
        if name.endswith("_SQL"):
            sql = getattr(tree, name)
            fields = {f for _, f, _, _ in string.Formatter().parse(sql) if f is not None}
            assert all(f.isidentifier() for f in fields), (name, fields)
            sql.format(**{f: ":'x'" for f in fields})


def test_paint_segments(tree, client):
    rows(client.post("/kits", params={"wikitree_id": "Tester-2", "ged_id": "F600006"}), 201)
    tree.matches = {
        ("A100001", "B200002"): {"total_cm": 42.5,
                                 "segs": [[1, 100, 200, 10.0, 500], [1, 150, 250, 12.0, 600],
                                          [5, 1, 9, 30.5, 900], [7, 1, 5, 3.0, 50], [23, 1, 5, 8.0, 100]]},
        ("A100001", "F600006"): {"total_cm": 10.0, "segs": [[5, 1, 9, 10.0, 900]]},
        ("A100001", "C300003"): {"total_cm": 0, "segs": []},
        ("A100001", "E500005"): {"total_cm": 55.0, "segs": []},
    }

    def paint(**q):
        return [(r["ged_id"], r["result"], r["chromosome"], r["start_pos"], r["cm"])
                for r in rows(client.get("/segments/paint", params={"base": "a100001"} | q))]

    # no set: every kit it was compared with; Tester-2's kit with more segments is painted
    assert paint() == [
        ("B200002", "segments", "1", "100", "12.0"), ("B200002", "segments", "5", "1", "30.5"),
        ("B200002", "segments", "23", "1", "8.0"),
        ("E500005", "matrix total", "", "", ""), ("C300003", "no match", "", "", ""),
        ("F600006", "same person as B200002", "", "", "")]
    assert paint(chromosomes="5", min_cm=0)[0] == ("B200002", "segments", "5", "1", "30.5")
    assert paint(chromosomes="x")[0] == ("B200002", "segments", "23", "1", "8.0")
    # by person and by kit; the not-compared kit is listed, the base's own kit is not
    got = paint(kits="Tester-2;GX7000007,a100001", chromosomes="7")
    assert got == [("GX7000007", "not compared", "", "", ""),
                   ("B200002", "nothing at this cM or on these chromosomes", "", "", ""),
                   ("F600006", "same person as B200002", "", "", "")]
    assert len(paint(tag="paternal")) == 3 + 4       # B's segments, then GX, E, C, and F (Tester-2's tag)
    assert "chromosomes" in problem(client.get("/segments/paint?base=A100001&chromosomes=24"), 400)
    assert "No kit" in problem(client.get("/segments/paint?base=A100001&kits=Nobody-1"), 404)


def test_paint_a_person_across_sites(tree, client):
    # Tester-1 (A100001) and Tester-2 (B200002) on GEDmatch, and both on MyHeritage too
    mh1 = rows(client.post("/kits", params={"wikitree_id": "Tester-1", "site": "MyHeritage"}), 201)[0]["kit_id"]
    mh2 = rows(client.post("/kits", params={"wikitree_id": "Tester-2", "site": "MyHeritage"}), 201)[0]["kit_id"]
    tree.matches = {
        ("A100001", "B200002"): {"total_cm": 40.0, "segs": [[1, 100, 200, 40.0, 500]]},
        (mh1, mh2): {"total_cm": 50.0, "segs": [[1, 90, 210, 30.0, 500], [2, 5, 9, 20.0, 300]]},
        ("A100001", "C300003"): {"total_cm": 0, "segs": []},
    }

    def paint(base, **q):
        return [(r["ged_id"] or r["kit_id"], r["result"], r["chromosome"], r["cm"], r["site"], r["base_kit"])
                for r in rows(client.get("/segments/paint", params={"base": base} | q))]

    # by person: one row set per tester, the pair with more segments (MyHeritage) painted
    got = paint("Tester-1")
    assert got[:2] == [(mh2, "segments", "1", "30.0", "MyHeritage", mh1),
                       (mh2, "segments", "2", "20.0", "MyHeritage", mh1)]
    assert ("B200002", "same person as kit " + mh2, "", "", "", "") in got
    assert ("C300003", "no match", "", "", "", "") in got
    # one kit still paints that kit's own comparisons only
    assert paint("A100001")[0] == ("B200002", "segments", "1", "40.0", "GEDmatch", "A100001")
    assert "has no GEDmatch, MyHeritage or 23andMe kit" in problem(client.get("/segments/paint?base=Nobody-1"), 404)
