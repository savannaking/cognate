"""dna.merge_people (db/changes/0001_schema.sql) run against a real, empty database
built from the changesets. Skipped unless DNA_TEST_DATABASE_URL names one that may be
written to freely (never the real tree database): each test runs in a transaction that is
rolled back.

    DNA_TEST_DATABASE_URL=postgresql://tree@localhost:5499/tree pytest tests/test_merge_sql.py
"""
import json
import os

import pytest

URL = os.environ.get("DNA_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="DNA_TEST_DATABASE_URL not set")

# WikiTree data with a father (Dad-1) and his son (Son-2, whose real profile has just been made);
# privately, the placeholder Son-0001 made before Son-2 was found, with a kit, a tag, a
# category, a reconstruction, a tree check and a private child (Kid-0001);
# a private sibling Sis-0001 with her own kit, whose tree check names Son-0001.
SETUP = """
INSERT INTO wikitree.person (id, wikitree_id, given_names, last_name_birth, gender, is_living,
                             no_children, no_siblings, father_id, birth_date)
VALUES (1, 'Dad-1', 'Dan', 'Dad', 'M', false, false, false, NULL, '1900-01-01'),
       (2, 'Son-2', 'Sam', 'Son', 'M', false, false, false, 1, '1925-01-01');
INSERT INTO wikitree.tree_private (wikitree_id, given_names, last_name_birth, gender, birth_year,
                                   is_living, father, notes)
VALUES ('Son-0001', 'Samuel', 'Son', 'M', 1926, false, 'Dad-1', 'from the kit'),
       ('Kid-0001', 'Kay', 'Son', 'F', 1950, true, 'Son-0001', NULL),
       ('Sis-0001', 'Sue', 'Son', 'F', 1928, true, 'Dad-1', NULL),
       ('Other-0001', 'Sammy', 'Son', 'M', NULL, true, NULL, 'mine');
INSERT INTO dna.kits (kit_id, site, private_id)
SELECT 1, 'GEDmatch', id FROM wikitree.tree_private WHERE wikitree_id = 'Son-0001'
UNION ALL SELECT 2, 'GEDmatch', id FROM wikitree.tree_private WHERE wikitree_id = 'Sis-0001'
UNION ALL SELECT 3, 'GEDmatch', id FROM wikitree.tree_private WHERE wikitree_id = 'Other-0001';
INSERT INTO dna.kits_gedmatch (kit_id, site, ged_id) VALUES (1, 'GEDmatch', 'A1'), (2, 'GEDmatch', 'B2'),
       (3, 'GEDmatch', 'C3');
INSERT INTO dna.matches (match_id, kit_id_1, kit_id_2) VALUES (1, 1, 2);
INSERT INTO dna.segments (segment_id, match_id, chromosome, start_pos, end_pos, cm)
VALUES (1, 1, 1, 100, 200000, 40);
INSERT INTO dna.tags (tag_id, label) VALUES (1, 'Valley'), (2, 'Paternal');
INSERT INTO dna.person_tags (tag_id, private_id)
SELECT 1, id FROM wikitree.tree_private WHERE wikitree_id = 'Son-0001'
UNION ALL SELECT 1, id FROM wikitree.tree_private WHERE wikitree_id = 'Other-0001'
UNION ALL SELECT 2, id FROM wikitree.tree_private WHERE wikitree_id = 'Son-0001';
INSERT INTO dna.ancestor_categories (private_id, category, fraction)
SELECT id, 'Origin A', 0.5 FROM wikitree.tree_private WHERE wikitree_id = 'Son-0001'
UNION ALL SELECT id, 'Maternal', NULL FROM wikitree.tree_private WHERE wikitree_id = 'Son-0001'
UNION ALL SELECT id, 'Origin A', 0.25 FROM wikitree.tree_private WHERE wikitree_id = 'Other-0001';
INSERT INTO dna.reconstructions (private_id, min_cm)
SELECT id, 7 FROM wikitree.tree_private WHERE wikitree_id = 'Son-0001';
INSERT INTO dna.tree_checks (tree_check_id, private_id, min_cm, reps, tail)
SELECT 1, id, 7, 1000, 0.5 FROM wikitree.tree_private WHERE wikitree_id = 'Sis-0001';
INSERT INTO dna.tree_check_pairs (tree_check_id, other, other_private_id, observed_cm, tree_mean_cm,
                                  tree_low, tree_high)
SELECT 1, 'Son-0001', id, 40, 2600, 2400, 2800 FROM wikitree.tree_private WHERE wikitree_id = 'Son-0001';
INSERT INTO wikitree.documented_tie (from_wikitree, to_wikitree, category)
VALUES ('Son-0001', 'Dad-1', 'baptism');
"""


@pytest.fixture
def db():
    import psycopg
    with psycopg.connect(URL) as conn:
        conn.execute("SET search_path = wikitree")
        conn.execute(SETUP)
        yield conn
        conn.rollback()


def one(db, sql, *args):
    return db.execute(sql, args).fetchone()


def merge(db, dup, surv, choices=None):
    return one(db, "SELECT dna.merge_people(%s, %s, %s::jsonb)", dup, surv,
               json.dumps(choices or {}))[0]


def test_private_into_wikitree_moves_everything(db):
    out = merge(db, "Son-0001", "Son-2", {"override": None})
    assert out["kits"] == 1 and out["tags"] == 2 and out["categories"] == 2
    assert out["reconstructions_moved"] == 1
    assert out["tree_check_pairs"] == 1 and out["private_children"] == 1
    assert out["documented_ties"] == 1
    # the kit, and so its match and segment, now belong to Son-2 in the WikiTree data
    assert one(db, "SELECT person_id, private_id FROM dna.kits WHERE kit_id = 1") == (2, None)
    assert one(db, "SELECT count(*) FROM dna.segments WHERE match_id = 1") == (1,)
    assert one(db, "SELECT count(*) FROM dna.person_tags WHERE person_id = 2") == (2,)
    assert one(db, "SELECT count(*) FROM dna.reconstructions WHERE person_id = 2") == (1,)
    assert one(db, "SELECT father FROM wikitree.tree_private WHERE wikitree_id = 'Kid-0001'") == ("Son-2",)
    assert one(db, "SELECT other, other_person_id, other_private_id FROM dna.tree_check_pairs") == \
        ("Son-2", 2, None)
    assert one(db, "SELECT from_wikitree FROM wikitree.documented_tie") == ("Son-2",)
    assert one(db, "SELECT count(*) FROM wikitree.tree_private WHERE wikitree_id = 'Son-0001'") == (0,)
    # the record keeps the deleted row
    before = one(db, "SELECT before FROM dna.person_merges WHERE duplicate = 'Son-0001'")[0]
    assert [r["wikitree_id"] for r in before["tree_private"] if r["wikitree_id"] == "Son-0001"]
    assert len(before["kits"]) == 1


def test_private_into_private_with_choices(db):
    out = merge(db, "Son-0001", "Other-0001", {
        "private_set": {"birth_year": "1926", "father": "Dad-1", "notes": "mine\n\nfrom the kit"},
        "categories": {"origin a": "duplicate"}})
    assert out["tags"] == 1                              # Valley was already there
    assert one(db, "SELECT birth_year, father, notes, given_names FROM wikitree.tree_private "
                   "WHERE wikitree_id = 'Other-0001'") == (1926, "Dad-1", "mine\n\nfrom the kit", "Sammy")
    assert one(db, "SELECT fraction FROM dna.ancestor_categories a JOIN wikitree.tree_private t "
                   "ON t.id = a.private_id WHERE t.wikitree_id = 'Other-0001' AND category = 'Origin A'") \
        == (0.5,)
    assert one(db, "SELECT count(*) FROM dna.kits k JOIN wikitree.tree_private t ON t.id = k.private_id "
                   "WHERE t.wikitree_id = 'Other-0001'") == (2,)


def test_category_kept_from_survivor_by_default(db):
    merge(db, "Son-0001", "Other-0001")
    assert one(db, "SELECT fraction FROM dna.ancestor_categories a JOIN wikitree.tree_private t "
                   "ON t.id = a.private_id WHERE t.wikitree_id = 'Other-0001' AND category = 'Origin A'") \
        == (0.25,)


def test_survivors_tree_check_stays(db):
    out = merge(db, "Sis-0001", "Other-0001")
    assert out["tree_checks_moved"] == 1
    db.execute("INSERT INTO dna.tree_checks (tree_check_id, private_id, min_cm, reps, tail) "
               "SELECT 2, id, 7, 1000, 0.5 FROM wikitree.tree_private WHERE wikitree_id = 'Son-0001'")
    out = merge(db, "Son-0001", "Other-0001")
    assert out["tree_checks_dropped"] == 1 and out["tree_check_kept"] is True


def test_parent_override_for_wikitree_survivor(db):
    out = merge(db, "Son-0001", "Son-2", {"override": {"father": "Dad-1", "mother": None}})
    assert out["override_set"] is True
    assert one(db, "SELECT father, mother FROM wikitree.tree_parent_overrides WHERE person_id = 2") == \
        ("Dad-1", None)


def test_wikitree_duplicate_refused(db):
    import psycopg
    with pytest.raises(psycopg.errors.RaiseException, match="only a private profile"):
        merge(db, "Son-2", "Other-0001")


def test_fields_on_wikitree_survivor_refused(db):
    import psycopg
    with pytest.raises(psycopg.errors.RaiseException, match="cannot be set here"):
        merge(db, "Son-0001", "Son-2", {"private_set": {"birth_year": "1926"}})


def run(db, sql, **params):
    """A tree.py query run on the test transaction, as PsycopgTree would run it."""
    return db.execute(sql.format(**{k: f"%({k})s" for k in params}), params).fetchall()


def test_merge_extras(db):
    from dna_api.tree import MERGE_EXTRAS_SQL
    got = json.loads(run(db, MERGE_EXTRAS_SQL, duplicate="Son-0001", survivor="Sis-0001")[0][0])
    assert got["duplicate"]["reconstruction"]["segments"] == 0
    assert got["duplicate"]["documented_ties"] == 1
    assert got["survivor"]["reconstruction"] is None
    assert got["cross_matches"] == [{"kit_1": "A1", "kit_2": "B2", "site": "GEDmatch", "total_cm": 40}]


def test_merges_list(db):
    from dna_api.tree import MERGES_SQL
    merge(db, "Son-0001", "Son-2")
    got = json.loads(run(db, MERGES_SQL, wikitree_id="Son-2")[0][0])
    assert [(m["duplicate"], m["survivor"]) for m in got] == [("Son-0001", "Son-2")]
    assert json.loads(run(db, MERGES_SQL, wikitree_id="Dad-1")[0][0]) == []


def test_notes_go_to_a_wikitree_survivor(db):
    db.execute("SELECT dna.merge_people('Son-0001', 'Son-2', '{\"notes\": \"from the kit\"}'::jsonb)")
    assert one(db, "SELECT person_id, notes FROM wikitree.person_notes") == (2, "from the kit")
