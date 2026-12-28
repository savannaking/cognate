"""Fetching from WikiTree into a real database: wikitree.save_profiles and the queue
(db/changes/0001_schema.sql) and the worker (sync.py), with a made-up WikiTree. Skipped
unless DNA_TEST_DATABASE_URL names an empty database built from the changesets that may be
written to freely; each test runs in a transaction that is rolled back.
"""
import os

import pytest

from dna_api import tree as tree_mod
from dna_api.sync import RETRY_MINUTES, Sync
from dna_api.wikitree_api import NotOnWikiTree, WikiTreeUnavailable

URL = os.environ.get("DNA_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="DNA_TEST_DATABASE_URL not set")

# Me, living, whose father has died and was entered by his WikiTree ID, with a kit and a note.
SETUP = """
INSERT INTO wikitree.tree_private (wikitree_id, given_names, last_name_birth, gender, is_living, father, notes)
VALUES ('Me-0001', 'Mo', 'Sample', 'F', true, 'Sample-10', NULL),
       ('Sample-10', NULL, 'Sample', 'M', false, NULL, 'told by Mo');
INSERT INTO dna.kits (kit_id, site, private_id)
SELECT 1, 'Ancestry', id FROM wikitree.tree_private WHERE wikitree_id = 'Sample-10';
INSERT INTO dna.tags (tag_id, label) VALUES (1, 'Paternal');
INSERT INTO dna.person_tags (tag_id, private_id)
SELECT 1, id FROM wikitree.tree_private WHERE wikitree_id = 'Sample-10';
"""


class _Tree(tree_mod._Base):
    """tree.py's SQL run on one open transaction, so a test can roll back."""

    def __init__(self, conn):
        self.conn = conn

    def _rows(self, sql, params):
        cur = self.conn.execute(sql.format(**{k: f"%({k})s" for k in params}), params)
        return [[str(x) for x in r] for r in cur.fetchall()] if cur.description else []

    def one(self, sql, *args):
        return self.conn.execute(sql, args).fetchone()


class WikiTree:
    """A made-up WikiTree: a father, his parents, and two more generations above them."""

    def __init__(self):
        self.down, self.calls = False, []
        self.member, self.trusted = None, set()       # signed in; whose private profiles they can read
        self.merged = {}                       # old id -> new id
        self.p = {i: {"id": i, "wikitree_id": f"Sample-{i}", "given_names": f"P{i}", "gender": s,
                      "father_id": f, "mother_id": m, "is_living": False, "spouses": [], "categories": []}
                  for i, s, f, m in [(10, "M", 11, 12), (11, "M", 13, None), (12, "F", None, None),
                                     (13, "M", 14, None), (14, "M", None, None)]}
        self.p[11]["spouses"] = [{"id": 12, "date": "19000500", "place": "Springfield"}]
        self.p[12]["spouses"] = [{"id": 11, "date": "19000500", "place": "Springfield"}]
        self.p[10]["categories"] = ["Springfield"]

    def person(self, key):
        self.calls.append(key)
        if self.down:
            raise WikiTreeUnavailable("Could not reach WikiTree (offline).")
        who = next((r for r in self.p.values() if key.lower() in (r["wikitree_id"].lower(), str(r["id"]))), None)
        if who is None:
            raise NotOnWikiTree(f"WikiTree has no public profile {key}.")
        return who

    def people(self, ids):
        self.calls.append(list(ids))
        if self.down:
            raise WikiTreeUnavailable("Could not reach WikiTree (offline).")
        moved = {i: self.merged[i] for i in ids if i in self.merged}
        return [self.p[i] for i in dict.fromkeys(moved.get(i, i) for i in ids) if i in self.p
                and (not self.p[i]["is_living"] or self.member and i in self.trusted)], moved

    def still_in(self):
        return self.member is not None


@pytest.fixture
def db():
    import psycopg
    with psycopg.connect(URL) as conn:
        conn.execute("SET search_path = wikitree")
        conn.execute(SETUP)
        yield _Tree(conn)
        conn.rollback()


@pytest.fixture
def wt():
    return WikiTree()


@pytest.fixture
def fetched(db, wt):
    """The father has been fetched."""
    s = Sync(db, wt)
    s.ask("Sample-10", "added")
    assert s.work() and not s.work()
    return s


def refresh(s):
    # (a test is one transaction, in which now() stands still)
    s.tree.conn.execute("UPDATE person SET fetched_at = fetched_at - interval '1 day'")
    s.ask(None)
    while s.work():
        pass


def test_a_stand_in_becomes_the_real_profile(db, fetched):
    p = db.person("Sample-10")
    assert (p["private"], p["given_names"], p["father"], p["mother"]) == (False, "P10", "Sample-11", "Sample-12")
    assert db.person("Me-0001")["father"] == "Sample-10"
    assert [a.wikitree_id for a in db.ancestry(["Me-0001"])].count("Sample-13") == 1
    [kit] = db.kits()
    assert (kit["wikitree_id"], kit["tags"]) == ("Sample-10", ["Paternal"])
    assert db.one("SELECT before->>'notes' FROM wikitree.replaced_standins") == ("told by Mo",)
    assert p["notes"] == "told by Mo"
    # saved as the dumps were
    assert db.one("SELECT count(*), min(marriage_date::text), min(date_precision::text) FROM marriage") == (1, "1900-05-01", "month")
    assert db.one("SELECT c.slug FROM person_category JOIN category c ON c.id = category_id WHERE person_id = 10") == ("Springfield",)


def test_every_line_to_its_end_and_nobody_twice(db, wt):
    wt.p[12] |= {"father_id": 13, "mother_id": 99}      # the lines meet; 99 is private
    s = Sync(db, wt)
    s.ask("Sample-10", "added")
    s.work()
    assert db.wikitree_ids() == [10, 11, 12, 13, 14]
    assert wt.calls == ["Sample-10", [11, 12], [13, 99], [14]]
    assert db.one("SELECT state, total, done, added FROM fetch_jobs") == ("done", 5, 5, 5)
    e = db.person_fetch("Sample-12")
    assert (e["father_on_wikitree"], e["mother_on_wikitree"], e["fetch"]) == (False, True, None)


def test_a_refresh_goes_on_where_a_line_stopped(db, fetched, wt):
    db.conn.execute("DELETE FROM person WHERE id IN (13, 14)")      # as four generations left it
    refresh(fetched)
    assert db.wikitree_ids() == [10, 11, 12, 13, 14]


def test_a_fetch_cut_off_goes_on(db, wt):
    s = Sync(db, wt)
    s.ask("Sample-10", "added")
    people = wt.people

    def offline_later(ids):
        wt.down = 13 in ids
        return people(ids)
    wt.people = offline_later
    s.work()
    assert db.wikitree_ids() == [10, 11, 12]
    assert db.one("SELECT state, attempts, done FROM fetch_jobs") == ("queued", 1, 3)
    wt.down, wt.people, wt.calls = False, people, []
    db.conn.execute("UPDATE fetch_jobs SET not_before = now()")
    s.work()
    assert wt.calls == ["Sample-10", [13], [14]]
    assert db.one("SELECT state, done, added FROM fetch_jobs") == ("done", 5, 5)


def test_a_refresh_cut_off_does_not_start_over(db, fetched, wt):
    fetched.ask(None)
    db.conn.execute("UPDATE person SET fetched_at = now() - interval '1 day' WHERE id > 12")
    wt.calls = []
    fetched.work()
    assert wt.calls == [[13, 14]]


def test_someone_added_during_a_long_fetch_goes_first(db, wt):
    wt.p[30] = dict(wt.p[14], id=30, wikitree_id="Sample-30")
    s = Sync(db, wt)
    s.ask("Sample-10", "added")
    people = wt.people

    def add_someone(ids):
        if 11 in ids:
            s.ask("Sample-30", "added")
        return people(ids)
    wt.people = add_someone
    s.work()
    assert wt.calls == ["Sample-10", [11, 12], "Sample-30", [13], [14]]
    assert not s.work()


def test_a_parent_named_by_an_id_that_was_merged(db, wt):
    wt.p[11]["father_id"] = 8
    wt.merged = {8: 13}
    s = Sync(db, wt)
    s.ask("Sample-10", "added")
    s.work()
    assert db.person("Sample-11")["father"] == "Sample-13" and db.person("Sample-14")


def test_a_parent_entered_here_that_wikitree_lacks(db, wt):
    db.insert_private({"wikitree_id": "Extra-7", "is_living": "false", "gender": "F"})
    db.insert_private({"wikitree_id": "Sample-12", "is_living": "false", "mother": "Extra-7", "father": "Sample-10"})
    wt.p[12]["father_id"] = 13
    s = Sync(db, wt)
    s.ask("Sample-10", "added")
    s.work()
    p = db.person("Sample-12")
    assert (p["private"], p["father"], p["mother"]) == (False, "Sample-13", "Extra-7")
    wt.p[7] = dict(wt.p[14], id=7, wikitree_id="Extra-7", gender="F")
    wt.p[12]["mother_id"] = 7
    refresh(s)                                  # WikiTree has it now: the override goes
    assert db.parent_overrides() == [] and db.person("Sample-12")["mother"] == "Extra-7"


def test_a_living_person_under_a_real_id_stays_private(db, wt):
    db.insert_private({"wikitree_id": "Sample-12", "is_living": "true", "given_names": "Mine"})
    s = Sync(db, wt)
    s.ask("Sample-10", "added")
    s.work()
    assert db.person("Sample-12")["given_names"] == "Mine"


def test_wikitree_says_they_are_living(db, wt):
    wt.p[10]["is_living"] = True
    s = Sync(db, wt)
    s.ask("Sample-10", "added")
    s.work()
    assert db.person("Sample-10")["private"] and db.wikitree_ids() == []
    [j] = db.fetch_status()["fetches"]
    assert j["state"] == "failed" and "living" in j["message"]


def test_refresh_brings_changes(db, fetched, wt):
    wt.p[10] |= {"given_names": "Paul", "wikitree_id": "Renamed-10"}
    del wt.p[11]                                # gone from WikiTree, or private now: kept
    wt.p[15] = dict(wt.p[14], id=15, wikitree_id="Sample-15", father_id=14)
    wt.p[12]["father_id"] = 15                  # a parent newly given on WikiTree
    refresh(fetched)
    assert db.person("Renamed-10")["given_names"] == "Paul"
    assert db.person("Me-0001")["father"] == "Renamed-10"
    assert db.person("Sample-11") is not None
    assert db.person("Sample-12")["father"] == "Sample-15"
    assert db.person("Sample-14") is not None
    r = db.fetch_status()["refresh"]
    assert (r["state"], r["total"], r["done"], r["changed"], r["added"]) == ("done", 6, 6, 2, 1)


def test_what_wikitree_leaves_out_is_kept(db, fetched, wt):
    wt.p[10] = {"id": 10, "wikitree_id": "Sample-10"}
    refresh(fetched)
    p = db.person("Sample-10")
    assert (p["given_names"], p["father"], p["sex"]) == ("P10", "Sample-11", "M")


def test_merged_on_wikitree(db, fetched, wt):
    wt.p[20] = dict(wt.p.pop(10), id=20, wikitree_id="Sample-20")
    wt.merged = {10: 20}
    refresh(fetched)
    assert db.person("Sample-10") is None
    assert db.person("Me-0001")["father"] == "Sample-20"
    [kit] = db.kits()
    assert (kit["wikitree_id"], kit["tags"]) == ("Sample-20", ["Paternal"])


def test_a_stand_in_under_an_id_that_was_merged_or_miscapitalised(db, wt):
    db.conn.execute("UPDATE tree_private SET wikitree_id = 'sample-10' WHERE wikitree_id = 'Sample-10'")
    db.conn.execute("UPDATE tree_private SET father = 'sample-10' WHERE father = 'Sample-10'")
    s = Sync(db, wt)
    s.ask("sample-10", "added")
    s.work()
    assert db.person("Me-0001")["father"] == "Sample-10" and not db.person("Sample-10")["private"]


def test_offline_then_back(db, wt):
    wt.down = True
    s = Sync(db, wt)
    db.queue_new_standins()                      # finds the stand-in by itself
    assert s.work() and not s.work()            # and then waits
    [j] = db.fetch_status()["fetches"]
    assert (j["state"], j["attempts"]) == ("queued", 1) and "offline" in j["message"]
    for _ in RETRY_MINUTES:
        db.conn.execute("UPDATE fetch_jobs SET not_before = now()")
        assert s.work()
    assert db.fetch_status()["fetches"][0]["state"] == "failed"
    db.queue_new_standins()
    assert not s.work()                         # not over and over
    wt.down = False
    refresh(s)                                  # the button tries them again too
    assert not db.person("Sample-10")["private"]


def test_nothing_is_refreshed_unless_asked(db, fetched, wt):
    db.conn.execute("UPDATE fetch_jobs SET finished_at = finished_at - interval '40 days'")
    db.conn.execute("UPDATE person SET fetched_at = fetched_at - interval '40 days'")
    db.queue_new_standins()
    assert not fetched.work()


def test_refreshing_one_person_takes_their_ancestors(db, fetched, wt):
    db.conn.execute("UPDATE person SET fetched_at = fetched_at - interval '1 day'")
    wt.p[14]["given_names"] = "Changed"
    wt.p[12]["given_names"] = "Not on this line"
    wt.p[14]["father_id"] = 15
    wt.p[15] = dict(wt.p[14], id=15, wikitree_id="Sample-15", father_id=None)
    wt.calls = []
    fetched.ask("Sample-11")
    fetched.work()
    assert wt.calls == ["Sample-11", [13, 14], [15]]
    assert db.person("Sample-14")["given_names"] == "Changed" and db.person("Sample-12")["given_names"] == "P12"
    assert db.one("SELECT state, total, done, added, changed FROM fetch_jobs ORDER BY job_id DESC LIMIT 1") == \
        ("done", 4, 4, 1, 1)


def test_cut_off_by_closing_the_app(db, wt):
    s = Sync(db, wt)
    s.ask("Sample-10", "added")
    db.next_fetch_job()                         # running, and the app closes
    assert not s.work()
    db.requeue_fetch_jobs()
    assert s.work() and db.person("Sample-10")["given_names"] == "P10"


def test_asking_twice_is_one_job(db, wt):
    s = Sync(db, wt)
    assert s.ask("Sample-10", "added")["job_id"] == s.ask("sample-10")["job_id"]
    assert s.ask(None)["job_id"] == s.ask(None)["job_id"]


# ---- signed in ---------------------------------------------------------------------------------


@pytest.fixture
def family(db, wt):
    """Signed in as Sample-1: a living father (2) who can be read, whose father is Sample-10 and
    whose mother (3) is living; and a living mother (4) whose profile doesn't list Sample-1."""
    db.conn.execute("DELETE FROM dna.kits; DELETE FROM dna.person_tags; DELETE FROM tree_private")
    for i, sex, f, m, year in [(1, "F", 2, 4, 1980), (2, "M", 10, 3, 1950), (3, "F", 11, None, 1925), (4, "F", None, None, 1952)]:
        wt.p[i] = {"id": i, "wikitree_id": f"Sample-{i}", "given_names": f"P{i}", "last_name_birth": "Sample",
                   "gender": sex, "birth_date": f"{year}0000", "father_id": f, "mother_id": m, "is_living": True}
    for i in range(10, 15):
        wt.p[i]["last_name_birth"] = "Sample"
    wt.member, wt.trusted = {"id": 1, "wikitree_id": "Sample-1"}, {1, 2, 3}
    s = Sync(db, wt)

    def fetch():
        s.ask("Sample-1", "signed_in")
        while s.work():
            pass
    return fetch


def test_the_living_are_kept_as_private_people(db, wt, family):
    family()
    me, dad = db.person("Sample-1"), db.person("Sample-2")
    assert (me["private"], me["is_living"], me["given_names"], me["father"], me["mother"]) == (True, True, "P1", "Sample-2", None)
    assert (dad["private"], dad["father"], dad["mother"]) == (True, "Sample-10", "Sample-3")
    assert db.person("Sample-3")["father"] == "Sample-11"
    assert db.wikitree_ids() == [10, 11, 12, 13, 14] and db.person("Sample-4") is None
    assert {a.wikitree_id for a in db.ancestry(["Sample-1"])} >= {"Sample-3", "Sample-14"}
    assert db.one("SELECT state FROM fetch_jobs") == ("done",)


def test_people_entered_before_are_recognised(db, wt, family):
    wt.p[10]["last_name_birth"] = "SAMPLE"
    for i, more in [("Sample-0004", {}), ("Sample-0003", {"is_living": "false", "father": "Sample-0004", "notes": "a note"}),
                    ("Sample-0002", {"father": "Sample-0003", "given_names": "Daddy"}), ("Maiden-0001", {}),
                    ("Sample-1", {"father": "Sample-0002", "mother": "Maiden-0001", "given_names": "Me"})]:
        db.insert_private({"wikitree_id": i, "last_name_birth": i.rpartition("-")[0], "is_living": "true"} | more)
    db.conn.execute("INSERT INTO dna.kits (kit_id, site, private_id) SELECT 1, 'Ancestry', id FROM tree_private WHERE wikitree_id = 'Sample-0003'")
    wt.trusted.add(4)                           # her surname at birth is another one than was entered
    family()
    me = db.person("Sample-1")
    assert (me["given_names"], me["father"], me["mother"]) == ("Me", "Sample-2", "Maiden-0001")
    assert (db.person("Sample-2")["given_names"], db.person("Sample-2")["father"]) == ("Daddy", "Sample-10")
    assert not db.person("Sample-10")["private"]            # he had died, and the kit came along
    assert [k["wikitree_id"] for k in db.kits()] == ["Sample-10"]
    assert not db.person("Sample-11")["private"]            # his father, two steps up
    assert db.one("SELECT string_agg(wikitree_id, ' ' ORDER BY wikitree_id) FROM tree_private WHERE placeholder") == ("Maiden-0001",)


def test_updating_the_living(db, wt, family):
    family()
    db.update_private("Sample-2", {"given_names": "Daddy"}, [])
    wt.p[2] |= {"given_names": "Paul", "birth_date": "19510102"}
    wt.p[1]["given_names"] = "Pam"
    wt.p[3]["is_living"] = False                # she has died since
    family()
    assert db.person("Sample-1")["given_names"] == "Pam"
    assert db.one("SELECT given_names, birth_year FROM tree_private WHERE wt_id = 2") == ("Daddy", 1951)
    gran = db.person("Sample-3")
    assert (gran["private"], gran["is_living"], db.person("Sample-2")["mother"]) == (False, False, "Sample-3")


def test_a_living_parent_of_someone_who_has_died(db, wt, family):
    wt.p[2]["is_living"] = False
    family()
    dad = db.person("Sample-2")
    assert (dad["private"], dad["father"], dad["mother"]) == (False, "Sample-10", "Sample-3")
    assert db.person("Sample-3")["private"]
    assert "Sample-3" in {a.wikitree_id for a in db.ancestry(["Sample-1"])}


def test_signed_out_the_living_stay_as_they_are(db, wt, family):
    family()
    wt.member = None
    s = Sync(db, wt)
    refresh(s)
    assert db.person("Sample-2")["given_names"] == "P2"
    s.ask("Sample-1", "signed_in")
    s.work()
    [j] = db.fetch_status()["fetches"]
    assert j["state"] == "failed" and "Sign in" in j["message"]
