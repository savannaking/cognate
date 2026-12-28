"""Undoing changes (db/changes/0001_schema.sql) in a real database. Skipped unless
DNA_TEST_DATABASE_URL names an empty database built from the changesets that may be written to
freely; each test runs in a transaction that is rolled back.
"""
import json
import os
import uuid
from contextlib import contextmanager

import pytest

from dna_api import tree as tree_mod
from test_merge_sql import SETUP

URL = os.environ.get("DNA_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="DNA_TEST_DATABASE_URL not set")

TABLES = [("wikitree.tree_private", "id"), ("wikitree.tree_parent_overrides", "person_id"),
          ("wikitree.person_notes", "person_id"), ("dna.kits", "kit_id"),
          ("dna.kits_gedmatch", "kit_id"), ("dna.matches", "match_id"), ("dna.segments", "segment_id"),
          ("dna.person_tags", "tag_id, person_id, private_id"), ("dna.ancestor_categories", "category_id"),
          ("dna.reconstructions", "reconstruction_id"), ("dna.reconstruction_segments", "segment_id"),
          ("dna.tree_checks", "tree_check_id"), ("dna.tree_check_pairs", "other"),
          ("dna.segment_sides", "segment_id"), ("wikitree.documented_tie", "id"), ("dna.person_merges", "merge_id")]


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


def everything(db):
    return {t: [r[0] for r in db.execute(f"SELECT to_jsonb(x) - 'updated_at' FROM {t} x ORDER BY {k}")]
            for t, k in TABLES}


@contextmanager
def change(db, label):
    """What dna-api does for one thing done in the app."""
    c = str(uuid.uuid4())
    db.execute("SELECT set_config('cognate.change', %s, true), set_config('cognate.change_label', %s, true)", (c, label))
    yield c
    db.execute("SELECT set_config('cognate.change', '', true)")


def undo(db, c, again=False):
    return one(db, "SELECT dna.undo_change(%s, %s)", c, again)[0]


def there_and_back(db, label, *statements):
    """Do it, undo it, do it again and undo it again: each time everything is as it was."""
    before = everything(db)
    with change(db, label) as c:
        for s in statements:
            db.execute(s)
    after = everything(db)
    assert after != before
    for _ in range(2):
        out = undo(db, c)
        assert "refused" not in out, out
        assert out["label"] == label and out["undone"] is True
        assert everything(db) == before
        out = undo(db, c, again=True)
        assert "refused" not in out, out
        assert everything(db) == after
    return undo(db, c)


ID = "(SELECT id FROM wikitree.tree_private WHERE wikitree_id = '%s')"


def test_delete_a_person(db):
    db.execute("DELETE FROM dna.kits WHERE kit_id = 3; DELETE FROM dna.ancestor_categories WHERE private_id = " + ID % "Other-0001")
    out = there_and_back(db, "Deleted Sammy Son", "DELETE FROM wikitree.tree_private WHERE wikitree_id = 'Other-0001'")
    assert out["people"] == ["Other-0001"]
    assert out["restored"] == [{"wikitree_id": "Other-0001", "is_living": True}]
    assert one(db, "SELECT count(*) FROM dna.person_tags WHERE private_id = " + ID % "Other-0001") == (1,)


@pytest.mark.parametrize("surv, choices", [
    ("Son-2", {"override": {"father": "Dad-1", "mother": None}, "notes": "mine"}),
    ("Other-0001", {"private_set": {"birth_year": "1926", "father": "Dad-1"}, "categories": {"origin a": "duplicate"}}),
])
def test_merge(db, surv, choices):
    there_and_back(db, "Merged", f"SELECT dna.merge_people('Son-0001', '{surv}', '{json.dumps(choices)}'::jsonb)")
    assert one(db, "SELECT count(*) FROM dna.person_merges") == (0,)


def test_merge_where_both_have_a_tree_check(db):
    db.execute("INSERT INTO dna.tree_checks (tree_check_id, private_id, min_cm, reps, tail) "
               "SELECT 2, id, 7, 1000, 0.5 FROM wikitree.tree_private WHERE wikitree_id = 'Son-0001'")
    there_and_back(db, "Merged", "SELECT dna.merge_people('Son-0001', 'Sis-0001', '{}'::jsonb)")


def test_delete_a_kit_with_its_segments(db):
    db.execute("INSERT INTO dna.segments (segment_id, match_id, chromosome, start_pos, end_pos, cm) VALUES (2, 1, 2, 100, 200000, 12)")
    there_and_back(db, "Deleted a DNA test", "DELETE FROM dna.kits WHERE kit_id = 1")
    assert one(db, "SELECT total_cm FROM dna.matches") == (52,)


def test_edits_renames_tags_and_parents(db):
    there_and_back(db, "Edited",
                   "UPDATE wikitree.tree_private SET notes = 'x', father = NULL WHERE wikitree_id = 'Sis-0001'",
                   "UPDATE wikitree.tree_private SET wikitree_id = 'Sis-0002' WHERE wikitree_id = 'Sis-0001'",
                   "INSERT INTO wikitree.tree_parent_overrides (person_id, father) VALUES (1, 'Sis-0002')",
                   "DELETE FROM dna.person_tags WHERE tag_id = 1",
                   "SELECT dna.place_kit(1, 'Son-2')")


def test_notes_on_someone_from_wikitree(db):
    out = there_and_back(db, "Changed the notes on Dad-1", "INSERT INTO wikitree.person_notes (person_id, notes) VALUES (1, 'a')")
    assert out["people"] == ["Dad-1"]
    db.execute("INSERT INTO wikitree.person_notes (person_id, notes) VALUES (1, 'a')")
    there_and_back(db, "Changed", "UPDATE wikitree.person_notes SET notes = 'b'")
    there_and_back(db, "Changed", "DELETE FROM wikitree.person_notes")
    with change(db, "One") as c:
        db.execute("UPDATE wikitree.person_notes SET notes = 'b'")
    db.execute("UPDATE wikitree.person_notes SET notes = 'c'")
    assert undo(db, c) == {"refused": "The note on Dad-1 has been changed since."}


def test_adding_with_a_parent_is_one_change(db):
    out = there_and_back(db, "Added Zoë Tester",
                         "INSERT INTO wikitree.tree_private (wikitree_id, last_name_birth) VALUES ('Tester-0001', 'Tester')",
                         "INSERT INTO wikitree.tree_private (wikitree_id, father) VALUES ('Tester-0002', 'Tester-0001')",
                         "UPDATE wikitree.tree_private SET mother = 'Tester-0002' WHERE wikitree_id = 'Kid-0001'")
    assert out["people"] == ["Kid-0001"] and out["restored"] == []


def test_what_else_changed_is_kept(db):
    with change(db, "One") as c:
        db.execute("UPDATE wikitree.tree_private SET notes = 'x' WHERE wikitree_id = 'Sis-0001'")
    db.execute("UPDATE wikitree.tree_private SET birth_year = 1930 WHERE wikitree_id = 'Sis-0001'")
    assert undo(db, c)["people"] == ["Sis-0001"]
    assert one(db, "SELECT notes, birth_year FROM wikitree.tree_private WHERE wikitree_id = 'Sis-0001'") == (None, 1930)


def test_a_later_change_to_the_same_thing_comes_first(db):
    with change(db, "One") as c:
        db.execute("UPDATE wikitree.tree_private SET notes = 'x' WHERE wikitree_id = 'Sis-0001'")
    with change(db, "Two") as d:
        db.execute("UPDATE wikitree.tree_private SET notes = 'y' WHERE wikitree_id = 'Sis-0001'")
    now = everything(db)
    assert undo(db, c) == {"refused": 'Sue Son has been changed since. Undo "Two" first.'}
    assert everything(db) == now
    undo(db, d)
    assert undo(db, c)["undone"] is True
    assert undo(db, c) == {"refused": "It is undone already."}
    assert undo(db, d, again=True)["refused"].startswith("Sue Son has been changed since.")


def add_zoe(db):
    with change(db, "Added Zoë") as c:
        db.execute("INSERT INTO wikitree.tree_private (wikitree_id, given_names, is_living) VALUES ('Zoe-0001', 'Zoë', true)")
    return c


@pytest.mark.parametrize("since, why", [
    ("INSERT INTO dna.person_tags (tag_id, private_id) SELECT 1, " + ID % "Zoe-0001", "A tag has been added to it since."),
    ("INSERT INTO dna.kits (kit_id, site, private_id) SELECT 9, 'Ancestry', " + ID % "Zoe-0001", "Something entered since depends on it"),
    ("UPDATE wikitree.tree_private SET mother = 'Zoe-0001' WHERE wikitree_id = 'Kid-0001'", "Kid-0001 has been given them as a parent"),
    ("UPDATE wikitree.tree_private SET notes = 'x' WHERE wikitree_id = 'Zoe-0001'", "Zoë has been changed since"),
    ("DELETE FROM wikitree.tree_private WHERE wikitree_id = 'Zoe-0001'", "Zoë has been removed since"),
])
def test_an_add_that_has_been_built_on_stays(db, since, why):
    c = add_zoe(db)
    db.execute(since)
    now = everything(db)
    assert why in undo(db, c)["refused"]
    assert everything(db) == now


def test_put_back_needs_the_parents_to_be_there(db):
    with change(db, "Deleted Kay") as c:
        db.execute("DELETE FROM wikitree.tree_private WHERE wikitree_id = 'Kid-0001'")
    db.execute("UPDATE wikitree.tree_private SET wikitree_id = 'Son-0009' WHERE wikitree_id = 'Son-0001'")
    assert "Son-0001 isn't here any more" in undo(db, c)["refused"]


def test_no_loops(db):
    with change(db, "Removed a father") as c:
        db.execute("UPDATE wikitree.tree_private SET father = NULL WHERE wikitree_id = 'Kid-0001'")
    db.execute("UPDATE wikitree.tree_private SET mother = 'Kid-0001' WHERE wikitree_id = 'Son-0001'")
    assert "ancestor" in undo(db, c)["refused"]


def test_same_id_taken_since(db):
    with change(db, "Deleted Kay") as c:
        db.execute("DELETE FROM wikitree.tree_private WHERE wikitree_id = 'Kid-0001'")
    db.execute("INSERT INTO wikitree.tree_private (wikitree_id) VALUES ('Kid-0001')")
    assert undo(db, c) == {"refused": "Kay Son is here again already."}


def test_stand_in_replaced_by_wikitree_since(db):
    """A father added by his WikiTree ID, with a kit. WikiTree's profile then takes his place."""
    with change(db, "Added a father") as c:
        db.execute("INSERT INTO wikitree.tree_private (wikitree_id, last_name_birth, gender, is_living) VALUES ('Sample-10', 'Sample', 'M', false)")
        db.execute("UPDATE wikitree.tree_private SET father = 'Sample-10' WHERE wikitree_id = 'Other-0001'")
    with change(db, "Moved a kit") as d:
        db.execute("SELECT dna.place_kit(3, 'Sample-10')")
    db.execute("SELECT wikitree.save_people(%s::jsonb, '{}', '{}')", (json.dumps(
        [{"id": 10, "wikitree_id": "Sample-10", "last_name_birth": "Sample", "gender": "M", "is_living": False}]),))
    assert one(db, "SELECT person_id, private_id FROM dna.kits WHERE kit_id = 3") == (10, None)
    assert undo(db, d)["people"] == ["Other-0001", "Sample-10"]
    assert undo(db, c)["people"] == ["Other-0001"]
    assert one(db, "SELECT father FROM wikitree.tree_private WHERE wikitree_id = 'Other-0001'") == (None,)
    assert one(db, "SELECT count(*) FROM wikitree.person WHERE id = 10") == (1,)


def test_what_is_not_recorded(db):
    """Without a change named (the WikiTree worker), and what comes to nothing."""
    db.execute("DELETE FROM wikitree.tree_private WHERE wikitree_id = 'Kid-0001'")
    with change(db, "Nothing"):
        db.execute("INSERT INTO wikitree.tree_private (wikitree_id) VALUES ('Zoe-0001')")
        db.execute("DELETE FROM wikitree.tree_private WHERE wikitree_id = 'Zoe-0001'")
    assert one(db, "SELECT count(*) FROM dna.change_rows") == (0,)


class _Tree(tree_mod._Base):
    def __init__(self, conn):
        self.conn = conn

    def _rows(self, sql, params):
        cur = self.conn.execute(sql.format(**{k: f"%({k})s" for k in params}), params)
        return [[str(x) for x in r] for r in cur.fetchall()]


def test_through_the_tree(db):
    tree = _Tree(db)
    c = add_zoe(db)
    [row] = tree.changes()
    assert (row["change_id"], row["label"], row["undone_at"]) == (c, "Added Zoë", None)
    assert tree.undo_change(c)["undone"] is True
    [row] = tree.changes()
    assert row["undone_at"]
    assert tree.undo_change(c, again=True) == {
        "label": "Added Zoë", "undone": False, "people": ["Zoe-0001"],
        "restored": [{"wikitree_id": "Zoe-0001", "is_living": True}]}
    assert tree.changes()[0]["undone_at"] is None
    assert tree.undo_change(str(uuid.uuid4())) == {"unknown": True}
