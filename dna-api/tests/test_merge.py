"""previewMerge, mergePeople and listMerges, on the fake tree (the database side is
test_merge_sql.py)."""


def preview(client, dup, surv):
    r = client.get("/merge/preview", params={"duplicate": dup, "survivor": surv})
    assert r.status_code == 200, r.text
    return r.json()


def field(pv, name):
    return next(f for f in pv["fields"] if f["field"] == name)


def test_placeholder_into_wikitree_profile(client, tree):
    pv = preview(client, "Unknown-0001", "Indb-4")
    assert pv["blocked"] == "" and pv["needs_choice"] == []
    assert pv["duplicate"]["kits"] == [{"kit": "GX7000007", "site": "GEDmatch", "managed": False}]
    # a WikiTree survivor's own details are WikiTree's: shown, not chosen
    sex = field(pv, "sex")
    assert (sex["duplicate"], sex["survivor"], sex["status"], sex["editable"]) == ("M", "F", "conflict", False)
    assert any("WikiTree profile" in w and "sex" in w for w in pv["warnings"])
    assert any("GEDmatch kits" in w for w in pv["warnings"])          # Indb-4 has one already
    assert field(pv, "father")["status"] == "keep"
    r = client.post("/merge", params={"duplicate": "Unknown-0001", "survivor": "Indb-4"})
    assert r.status_code == 200, r.text
    assert r.json()["kits"] == 1 and "Merged Unknown-0001 into Indb-4" in r.json()["message"]
    assert tree.merged[2] == {}                     # nothing to set on a WikiTree survivor
    assert "Unknown-0001" not in tree.private
    assert {k["wikitree_id"] for k in tree.rows if k["ged_id"] == "GX7000007"} == {"Indb-4"}


def test_wikitree_profile_cannot_be_the_duplicate(client):
    pv = preview(client, "Indb-4", "Unknown-0001")
    assert "merge WikiTree profiles on WikiTree" in pv["blocked"]
    r = client.post("/merge", params={"duplicate": "Indb-4", "survivor": "Unknown-0001"})
    assert r.status_code == 409 and "on WikiTree" in r.json()["detail"]


def test_ancestor_refused(client):
    pv = preview(client, "Tester-1", "Tester-3")
    assert "ancestor of Tester-3" in pv["blocked"]


def test_same_person_refused(client):
    r = client.get("/merge/preview", params={"duplicate": "Tester-1", "survivor": "tester-1"})
    assert r.status_code == 400


def test_conflict_must_be_chosen(client, tree):
    pv = preview(client, "Tester-2", "Unknown-0001")
    assert pv["needs_choice"] == ["given_names", "last_name_birth"]
    assert field(pv, "father")["status"] == "fill" and field(pv, "father")["default"] == "duplicate"
    r = client.post("/merge", params={"duplicate": "Tester-2", "survivor": "Unknown-0001"})
    assert r.status_code == 409 and "given_names, last_name_birth" in r.json()["detail"]
    r = client.post("/merge", params={"duplicate": "Tester-2", "survivor": "Unknown-0001",
                                      "take": "given_names", "keep": "last_name_birth"})
    assert r.status_code == 200, r.text
    # the duplicate's name taken, its father filled in, the survivor's surname kept
    assert tree.merged[2]["private_set"] == {"given_names": "Bobby", "father": "Two-0001"}
    assert tree.private["Unknown-0001"]["father"] == "Two-0001"


def test_fill_can_be_refused(client, tree):
    r = client.post("/merge", params={"duplicate": "Tester-2", "survivor": "Unknown-0001",
                                      "keep": "given_names,last_name_birth,father"})
    assert r.status_code == 200, r.text
    assert tree.merged[2]["private_set"] == {}


def test_notes_kept_both_by_default(client, tree):
    tree.private["Tester-2"]["notes"] = "from the kit"
    tree.private["Unknown-0001"]["notes"] = "mine"
    pv = preview(client, "Tester-2", "Unknown-0001")
    assert field(pv, "notes")["default"] == "both" and "notes" not in pv["needs_choice"]
    client.post("/merge", params={"duplicate": "Tester-2", "survivor": "Unknown-0001",
                                  "keep": "given_names,last_name_birth"})
    assert tree.merged[2]["private_set"]["notes"] == "mine\n\nfrom the kit"


def test_unknown_choice(client):
    r = client.post("/merge", params={"duplicate": "Tester-2", "survivor": "Unknown-0001",
                                      "take": "eye_colour"})
    assert r.status_code == 400 and "eye_colour" in r.json()["detail"]


def test_parent_override_for_wikitree_survivor(client, tree):
    tree.private["Unknown-0001"]["mother"] = "Parent-2"
    pv = preview(client, "Unknown-0001", "Indb-4")
    assert field(pv, "mother")["status"] == "fill" and field(pv, "mother")["editable"]
    client.post("/merge", params={"duplicate": "Unknown-0001", "survivor": "Indb-4"})
    assert tree.merged[2]["override"]["mother"] == "Parent-2"
    assert tree.merged[2]["override"]["father"] == "Parent-1"


def test_cross_match_warned(client, tree):
    tree.matches[("GX7000007", "E500005")] = {"total_cm": 3400, "segs": []}
    pv = preview(client, "Unknown-0001", "Indb-4")
    assert any("3400 cM" in w for w in pv["warnings"])


def test_list_merges(client):
    client.post("/merge", params={"duplicate": "Unknown-0001", "survivor": "Indb-4"})
    r = client.get("/merges", params={"wikitree_id": "Indb-4"})
    assert r.text.splitlines() == ["merge_id,merged_at,duplicate,survivor,summary",
                                   "1,2026-12-19 21:00:00+00,Unknown-0001,Indb-4,kits=1"]
