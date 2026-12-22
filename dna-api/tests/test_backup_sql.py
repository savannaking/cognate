"""Saving and restoring (dna_api/backup.py) in a real database. Skipped unless
DNA_TEST_DATABASE_URL names an empty database built from the changesets that may be written to
freely; each test runs in a transaction that is rolled back.
"""
import io
import json
import os
import zipfile
from pathlib import Path

import pytest

from dna_api import backup
from dna_api.backup import BackupError, NotReplaced
from dna_api.migrations import Changeset, load
from test_merge_sql import SETUP

URL = os.environ.get("DNA_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="DNA_TEST_DATABASE_URL not set")

CHANGES = load(Path(__file__).resolve().parents[2] / "db" / "changes")
AWKWARD = 'Zoë "Zo", \\N\nof Example\t'


@pytest.fixture
def db():
    import psycopg
    with psycopg.connect(URL) as conn:
        conn.execute("SET search_path = wikitree")
        conn.execute(SETUP)
        conn.execute("SELECT set_config('cognate.change', gen_random_uuid()::text, true)")
        conn.execute("UPDATE tree_private SET notes = %s, given_names = ''", (AWKWARD,))
        conn.execute("SELECT set_config('cognate.change', '', true)")
        yield conn
        conn.rollback()


def everything(db):
    return {t: sorted(json.dumps(r[0], sort_keys=True) for r in db.execute(f"SELECT to_jsonb(x) FROM {t} x"))
            for t in backup._tables(db)}


def schema(db):
    return db.execute("""SELECT table_schema, table_name, column_name, data_type, is_nullable FROM information_schema.columns
                         WHERE table_schema IN ('dna', 'wikitree') ORDER BY 1, 2, 3""").fetchall()


def save(db):
    f = io.BytesIO()
    backup.write(db, f, CHANGES)
    return f


def changed(f, edit=lambda m: None, **files):
    """The same backup with backup.json edited, or other files in it."""
    out = io.BytesIO()
    with zipfile.ZipFile(f) as old, zipfile.ZipFile(out, "w") as new:
        for n in old.namelist():
            data = files.get(n.removesuffix(".csv").replace(".", "_"), old.read(n))
            if n == backup.MANIFEST:
                m = json.loads(data)
                edit(m)
                data = json.dumps(m)
            new.writestr(n, data)
    return out


def test_there_and_back(db):
    before, shape = everything(db), schema(db)
    assert before["dna.segments"] and before["dna.change_rows"]
    f = save(db)
    db.execute("DELETE FROM dna.kits")
    db.execute("INSERT INTO tree_private (wikitree_id) VALUES ('Later-0001')")
    replaced = everything(db)
    backup.restore(db, f, CHANGES, replace=True)
    assert everything(db) == before
    assert schema(db) == shape

    kept, counts = db.execute(f"SELECT replaced_file, replaced_counts FROM {backup.STATE}").fetchone()
    assert counts["kits"] == 0
    backup.restore(db, io.BytesIO(kept), CHANGES, replace=True, switching_back=True)
    assert everything(db) == replaced
    assert db.execute(f"SELECT saved_at FROM {backup.STATE}").fetchone() == (None,)


def test_new_rows_and_triggers_work_afterwards(db):
    [top] = db.execute("SELECT max(id) FROM tree_private").fetchone()
    backup.restore(db, save(db), CHANGES, replace=True)
    assert db.execute("INSERT INTO wikitree.tree_private (wikitree_id) VALUES ('Later-0001') RETURNING id").fetchone()[0] > top
    assert db.execute("SELECT count(*) FROM pg_trigger WHERE tgenabled <> 'O'").fetchone() == (0,)


def test_refuses_to_replace_a_tree_unasked(db):
    f, before = save(db), everything(db)
    with pytest.raises(NotReplaced):
        backup.restore(db, f, CHANGES, replace=False)
    assert everything(db) == before


def test_an_older_backup_is_brought_up_to_date(db):
    f = save(db)
    later = Changeset("cognate:later", ["ALTER TABLE wikitree.tree_private ADD COLUMN extra text;",
                                        "UPDATE wikitree.tree_private SET extra = 'was ' || wikitree_id;"])
    db.execute(later.sql)
    backup.restore(db, f, [*CHANGES, later], replace=True)
    assert db.execute("SELECT count(*) > 0 AND bool_and(extra = 'was ' || wikitree_id) FROM wikitree.tree_private").fetchone() == (True,)
    # and the tree it replaced, in the newer form, can be switched back to
    [kept] = db.execute(f"SELECT replaced_file FROM {backup.STATE}").fetchone()
    backup.restore(db, io.BytesIO(kept), [*CHANGES, later], replace=True, switching_back=True)


def refused(db, f, message, changes=CHANGES):
    """Refused with that message, and nothing has changed."""
    before = everything(db)
    with pytest.raises(BackupError, match=message):
        with db.transaction():
            backup.restore(db, f, changes, replace=True)
    assert everything(db) == before


def test_refuses_a_newer_one(db):
    f = save(db)
    refused(db, changed(f, lambda m: m["changesets"].append("cognate:9999")), "newer version")
    refused(db, changed(f, lambda m: m.update(format_version=2)), "newer version")


def test_refuses_what_is_not_a_backup(db):
    refused(db, io.BytesIO(b"hello"), "isn't a cognate backup")
    other = io.BytesIO()
    with zipfile.ZipFile(other, "w") as z:
        z.writestr("photo.txt", "x")
    refused(db, other, "isn't a cognate backup")


def test_refuses_a_damaged_one(db):
    f = save(db)
    refused(db, changed(f, dna_kits=b"kit_id\n1\n"), "damaged")
    refused(db, io.BytesIO(f.getvalue()[:-2000]), "isn't a cognate")
    # passes the checks on the file, and fails once it is being loaded
    import hashlib
    bad = b"tag_id,label\nx,y\n"
    def edit(m):
        next(t for t in m["tables"] if t["table"] == "dna.tags").update(sha256=hashlib.sha256(bad).hexdigest())
    refused(db, changed(f, edit, dna_tags=bad), "damaged")
    refused(db, changed(f, lambda m: m["tables"][0]["columns"].append("x; DROP TABLE dna.kits")), "damaged")
    refused(db, changed(f, lambda m: m["sequences"].popitem()), "damaged")


def test_one_wrong_byte_anywhere_is_found_or_makes_no_difference(db):
    good = save(db).getvalue()
    with backup.opened(io.BytesIO(good), CHANGES) as (z, m):
        parts = {n: z.read(n) for n in z.namelist()}
    found = 0
    for i in range(0, len(good), max(1, len(good) // 1500)):
        data = bytearray(good)
        data[i] ^= 0xFF
        try:
            with backup.opened(io.BytesIO(bytes(data)), CHANGES) as (z, _):
                assert {n: z.read(n) for n in z.namelist()} == parts     # it was a time stamp or so
        except BackupError:
            found += 1
    assert found > 500


def test_every_change_can_be_run_again_in_a_transaction(db):
    """What a restore does with all of them, from nothing."""
    db.execute("DROP SCHEMA dna, wikitree CASCADE")
    for c in CHANGES:
        backup.apply(db, c)
