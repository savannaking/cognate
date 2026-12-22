"""The segment-side cache (db/changes/0010_segment_sides.sql) written and read back through
tree.py's SQL, against a real, empty database built from the changesets. Skipped unless
DNA_TEST_DATABASE_URL names one that may be written to freely (never the real tree database):
each test runs in a transaction that is rolled back.

    DNA_TEST_DATABASE_URL=postgresql://tree@localhost:5499/tree pytest tests/test_sides_sql.py
"""
import os

import pytest

from dna_api import tree as tree_mod

URL = os.environ.get("DNA_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="DNA_TEST_DATABASE_URL not set")

# Me (kit 1) and two matches (kits 2 and 3) who each share a stretch of chromosome 3 with me.
SETUP = """
INSERT INTO wikitree.tree_private (wikitree_id, given_names, last_name_birth, gender, is_living)
VALUES ('Me-0001', 'Mary', 'Me', 'F', true),
       ('Ruth-0002', 'Ruth', 'Sample', 'F', false),
       ('Robert-0003', 'Robert', 'Example', 'M', false);
INSERT INTO dna.kits (kit_id, site, private_id)
SELECT 1, 'GEDmatch', id FROM wikitree.tree_private WHERE wikitree_id = 'Me-0001'
UNION ALL SELECT 2, 'GEDmatch', id FROM wikitree.tree_private WHERE wikitree_id = 'Ruth-0002'
UNION ALL SELECT 3, 'GEDmatch', id FROM wikitree.tree_private WHERE wikitree_id = 'Robert-0003';
INSERT INTO dna.kits_gedmatch (kit_id, site, ged_id)
VALUES (1, 'GEDmatch', 'SK1000001'), (2, 'GEDmatch', 'IR111111'), (3, 'GEDmatch', 'JK222222');
INSERT INTO dna.matches (match_id, kit_id_1, kit_id_2) VALUES (1, 1, 2), (2, 1, 3);
INSERT INTO dna.segments (segment_id, match_id, chromosome, start_pos, end_pos, cm)
VALUES (1, 1, 3, 112000000, 141000000, 24.6), (2, 2, 3, 120000000, 150000000, 26.1);
"""


class _Tree(tree_mod._Base):
    """tree.py's SQL run on one open transaction, so a test can roll back."""

    def __init__(self, conn):
        self.conn = conn

    def _rows(self, sql, params):
        cur = self.conn.execute(sql.format(**{k: f"%({k})s" for k in params}), params)
        return [[str(x) for x in r] for r in cur.fetchall()] if cur.description else []


@pytest.fixture
def db():
    import psycopg
    with psycopg.connect(URL) as conn:
        conn.execute("SET search_path = wikitree")
        conn.execute(SETUP)
        yield _Tree(conn)
        conn.rollback()


SORTED = [{"base_kit_id": 1, "segment_id": 1, "cluster": "3a", "side": "Dad-9",
           "strength": "firm", "firm_links": 1, "soft_links": 0},
          {"base_kit_id": 1, "segment_id": 2, "cluster": "3b", "side": "Mom-9",
           "strength": "firm", "firm_links": 1, "soft_links": 0}]
CLASH = [{"base_kit_id": 1, "segment_a": 1, "segment_b": 2, "chromosome": 3,
          "start_pos": 120000000, "end_pos": 141000000, "overlap_cm": 17.8,
          "says": "same", "against": "opposite"}]


def test_a_run_is_stored_and_read_back_with_the_people(db):
    assert db.save_segment_sides([1], SORTED, CLASH) == 3
    got = db.segment_sides([1])
    assert [(r["match_person"], r["match_kit"], r["cluster"], r["side"], r["strength"])
            for r in got] == [("Ruth-0002", "IR111111", "3a", "Dad-9", "firm"),
                              ("Robert-0003", "JK222222", "3b", "Mom-9", "firm")]
    assert got[0]["chromosome"] == "3" and got[0]["cm"] == "24.6"
    assert got[0]["base_kit"] == "SK1000001" and got[0]["site"] == "GEDmatch"
    [clash] = db.side_conflicts([1])
    assert (clash["person_a"], clash["person_b"], clash["says"], clash["against"]) == \
           ("Ruth-0002", "Robert-0003", "same", "opposite")
    assert clash["kit_a"] == "IR111111" and clash["overlap_cm"] == "17.8"


def test_rebuilding_replaces_the_last_run(db):
    db.save_segment_sides([1], SORTED, CLASH)
    db.save_segment_sides([1], SORTED[:1], [])
    assert len(db.segment_sides([1])) == 1
    assert db.side_conflicts([1]) == []


def test_another_tester_s_rows_are_left_alone(db):
    db.save_segment_sides([1], SORTED, CLASH)
    db.save_segment_sides([2], [], [])
    assert len(db.segment_sides([1])) == 2


def test_an_unsorted_cluster_keeps_its_letters_without_a_side(db):
    db.save_segment_sides([1], [SORTED[0] | {"side": None, "strength": None}], [])
    [row] = db.segment_sides([1])
    assert (row["cluster"], row["side"], row["strength"]) == ("3a", "", "")


def test_dropping_a_segment_takes_its_sorting_with_it(db):
    db.save_segment_sides([1], SORTED, CLASH)
    db.conn.execute("DELETE FROM dna.segments WHERE segment_id = 1")
    assert [r["segment_id"] for r in db.segment_sides([1])] == ["2"]
    assert db.side_conflicts([1]) == []
