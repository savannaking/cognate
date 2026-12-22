"""Saving everything to one file, and putting such a file back.

The file is a zip: backup.json, which says what is in it, and a CSV for each table of the dna and
wikitree schemas. It holds data only. Nothing in it is ever run: table and column names are
compared with the schema's own, and the rest goes in with COPY.

backup.json lists the changesets (db/changes) the data was made with. Restoring drops both
schemas, builds them again as they were then, loads the data, and applies the changesets that have come
since. All of it is one transaction, so it either works completely or changes nothing. This is why
a changeset can never be edited or removed once it has been released, may only touch those two
schemas, and has to be able to run in a transaction.

The tree a restore replaces is kept, as such a file, in dna.backup_state until the next restore.
"""
import hashlib
import io
import json
import struct
import tempfile
import zipfile
import zlib
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .migrations import Changeset, MigrationError, apply, load
from .tree import TreeUnavailable

FORMAT, FORMAT_VERSION = "cognate backup", 1
MANIFEST = "backup.json"
STATE = "dna.backup_state"          # not in a backup: it holds the tree replaced before
CHUNK = 1 << 20
IN_MEMORY = 32 << 20                # a bigger file is kept on disk while it is worked on

COUNTS = {"private_people": "wikitree.tree_private", "wikitree_people": "wikitree.person",
          "kits": "dna.kits", "matches": "dna.matches", "segments": "dna.segments"}

# Every table with the columns that can be written, those it refers to first where they can be.
TABLES_SQL = """
SELECT c.oid::int, n.nspname || '.' || c.relname,
       (SELECT array_agg(a.attname::text ORDER BY a.attnum) FROM pg_attribute a
         WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped AND a.attgenerated = ''),
       (SELECT coalesce(array_agg(DISTINCT f.confrelid::int), '{}') FROM pg_constraint f
         WHERE f.conrelid = c.oid AND f.contype = 'f' AND f.confrelid <> c.oid)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname IN ('dna', 'wikitree') AND c.relkind = 'r' ORDER BY 2
"""
SEQUENCES_SQL = """
SELECT n.nspname || '.' || c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname IN ('dna', 'wikitree') AND c.relkind = 'S' ORDER BY 1
"""
# How values are written, so that a file means the same on every computer.
SETTINGS_SQL = """
SET LOCAL datestyle = 'ISO, YMD'; SET LOCAL intervalstyle = 'iso_8601'; SET LOCAL timezone = 'UTC';
SET LOCAL extra_float_digits = 1; SET LOCAL bytea_output = 'hex'; SET LOCAL client_encoding = 'UTF8'
"""


class BackupError(Exception):
    """Why a file can't be restored, for a person to read."""


class NotReplaced(Exception):
    """There is a tree here, and nobody said to replace it."""


def _ident(qualified: str):
    from psycopg import sql
    return sql.Identifier(*qualified.split(".", 1))


def _tables(conn) -> dict[str, list[str]]:
    """{table: columns}, each table after the ones it refers to."""
    todo = {oid: (name, cols, set(refs)) for oid, name, cols, refs in conn.execute(TABLES_SQL)}
    out: dict[str, list[str]] = {}
    while todo:
        ready = [oid for oid, (_, _, refs) in todo.items() if not refs & todo.keys()]
        if not ready:
            raise RuntimeError(f"tables that refer to each other: {[t[0] for t in todo.values()]}")
        for oid in ready:
            name, cols, _ = todo.pop(oid)
            if name != STATE:
                out[name] = cols
    return out


def counts(conn) -> dict[str, int]:
    from psycopg import sql
    return {k: conn.execute(sql.SQL("SELECT count(*) FROM {}").format(_ident(t))).fetchone()[0]
            for k, t in COUNTS.items()}


def is_empty(found: dict[str, int]) -> bool:
    return not any(found.values())


def write(conn, out, changes: list[Changeset]) -> dict:
    """Write everything in the database to the file object `out`; returns what backup.json says.
    The caller's transaction must see one moment (repeatable read, or the tables locked)."""
    from psycopg import sql
    conn.execute(SETTINGS_SQL)
    tables = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, cols in _tables(conn).items():
            digest = hashlib.sha256()
            copy = sql.SQL("COPY {} ({}) TO STDOUT (FORMAT csv, HEADER)").format(
                _ident(name), sql.SQL(", ").join(map(sql.Identifier, cols)))
            with z.open(f"{name}.csv", "w", force_zip64=True) as f, conn.cursor() as cur:
                with cur.copy(copy) as rows:
                    for data in rows:
                        digest.update(data)
                        f.write(data)
                tables.append({"table": name, "columns": cols, "rows": cur.rowcount, "sha256": digest.hexdigest()})
        manifest = {
            "format": FORMAT, "format_version": FORMAT_VERSION,
            "made_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "counts": counts(conn), "changesets": [c.id for c in changes], "tables": tables,
            "sequences": {s: list(conn.execute(sql.SQL("SELECT last_value, is_called FROM {}").format(_ident(s))).fetchone())
                          for (s,) in conn.execute(SEQUENCES_SQL).fetchall()},
        }
        z.writestr(MANIFEST, json.dumps(manifest, indent=1, ensure_ascii=False))
    return manifest


NOT_ONE = "This isn't a cognate backup. Choose the .zip file that Save a backup made."
DAMAGED = "This backup is damaged or has been changed since it was saved, so it can't be restored. Try another copy of it."
NEWER = "This backup was made with a newer version of cognate. Update cognate, then restore it."


# What reading a file that isn't as it should be can come to.
UNREADABLE = (KeyError, TypeError, ValueError, AttributeError, NotImplementedError, RuntimeError, EOFError, OSError,
              struct.error, zipfile.BadZipFile, zlib.error)


@contextmanager
def opened(file, changes: list[Changeset]):
    """The zip and its backup.json, once the whole file has been checked."""
    try:
        z = zipfile.ZipFile(file)
    except UNREADABLE:
        raise BackupError(NOT_ONE) from None
    with z:
        try:
            m = json.loads(z.read(MANIFEST))
            if m["format"] != FORMAT:
                raise BackupError(NOT_ONE)
        except UNREADABLE:
            raise BackupError(NOT_ONE) from None
        try:
            if m["format_version"] > FORMAT_VERSION or set(m["changesets"]) - {c.id for c in changes}:
                raise BackupError(NEWER)
            if {f"{t['table']}.csv" for t in m["tables"]} | {MANIFEST} != set(z.namelist()):
                raise BackupError(DAMAGED)
            datetime.fromisoformat(m["made_at"])
            if set(m["counts"]) != set(COUNTS) or not all(type(n) is int for n in m["counts"].values()):
                raise BackupError(DAMAGED)
            for t in m["tables"]:
                digest = hashlib.sha256()
                with z.open(f"{t['table']}.csv") as f:
                    while data := f.read(CHUNK):
                        digest.update(data)
                if digest.hexdigest() != t["sha256"]:
                    raise BackupError(DAMAGED)
        except UNREADABLE:
            raise BackupError(DAMAGED) from None
        yield z, m


def _fill(conn, z: zipfile.ZipFile, m: dict) -> None:
    """Load the file into the schema it was made with, just built."""
    import psycopg
    from psycopg import sql
    tables = _tables(conn)
    sequences = {s for (s,) in conn.execute(SEQUENCES_SQL)}
    try:
        given = {t["table"]: t for t in m["tables"]}
        same = ({n: sorted(c) for n, c in tables.items()} == {n: sorted(t["columns"]) for n, t in given.items()}
                and sequences == set(m["sequences"]))
    except (KeyError, TypeError):
        same = False
    if not same:
        raise BackupError(DAMAGED)
    # what the changesets themselves put in is in the file too
    conn.execute(sql.SQL("TRUNCATE {}").format(sql.SQL(", ").join(map(_ident, tables))))
    try:
        for name in tables:
            t = given[name]
            # The rows are as they were: nothing to work out or to stamp again. References
            # between tables are still checked.
            conn.execute(sql.SQL("ALTER TABLE {} DISABLE TRIGGER USER").format(_ident(name)))
            copy = sql.SQL("COPY {} ({}) FROM STDIN (FORMAT csv, HEADER match)").format(
                _ident(name), sql.SQL(", ").join(map(sql.Identifier, t["columns"])))
            with z.open(f"{name}.csv") as f, conn.cursor() as cur:
                with cur.copy(copy) as into:
                    while data := f.read(CHUNK):
                        into.write(data)
                if cur.rowcount != t["rows"]:
                    raise BackupError(DAMAGED)
            conn.execute(sql.SQL("ALTER TABLE {} ENABLE TRIGGER USER").format(_ident(name)))
        for s, (last, called) in m["sequences"].items():
            conn.execute("SELECT setval(%s::regclass, %s, %s)", (s, last, called))
    except (psycopg.DataError, psycopg.IntegrityError, KeyError, TypeError, ValueError) as e:
        raise BackupError(DAMAGED) from e


def restore(conn, file, changes: list[Changeset], replace: bool, switching_back: bool = False) -> dict:
    """Put the file in the place of everything here, in the caller's transaction; returns its
    backup.json. What was here is kept in dna.backup_state."""
    from psycopg import sql
    with opened(file, changes) as (z, m):
        # Nothing may be written between the copy that is kept and the restore.
        conn.execute("SET LOCAL lock_timeout = '20s'")
        conn.execute(sql.SQL("LOCK TABLE {} IN ACCESS EXCLUSIVE MODE").format(
            sql.SQL(", ").join(map(_ident, [*_tables(conn), STATE]))))
        conn.execute("SET LOCAL lock_timeout = 0")
        here = counts(conn)
        if not is_empty(here) and not replace:
            raise NotReplaced()
        state = conn.execute(f"SELECT saved_at, replaced_at, replaced_saved_at, replaced_counts, replaced_file FROM {STATE}").fetchone()
        saved_at, *kept = state or (None,) * 5
        was_saved_at = kept[1]
        if not is_empty(here):
            with tempfile.SpooledTemporaryFile(IN_MEMORY) as f:
                write(conn, f, changes)
                f.seek(0)
                kept = [datetime.now(timezone.utc), saved_at, json.dumps(here), f.read()]
        elif kept[2] is not None:
            kept[2] = json.dumps(kept[2])

        then = set(m["changesets"])
        conn.execute("DROP SCHEMA dna, wikitree CASCADE")
        for c in changes:
            if c.id in then:
                apply(conn, c)
        conn.execute(SETTINGS_SQL)
        _fill(conn, z, m)
        for c in changes:
            if c.id not in then:
                apply(conn, c)
        # A file someone chose is a backup they have; the copy kept here is not.
        conn.execute(f"""INSERT INTO {STATE} (saved_at, replaced_at, replaced_saved_at, replaced_counts, replaced_file)
                         VALUES (%s, %s, %s, %s, %s)""",
                     (was_saved_at if switching_back else m["made_at"], *kept))
        return m


class Backups:
    def __init__(self, url: str | None, changes_dir: Path):
        self.url, self.changes_dir = url, changes_dir

    @contextmanager
    def _connect(self):
        import psycopg
        if not self.url:
            raise TreeUnavailable("Backups need DNA_API_DATABASE_URL")
        try:
            with psycopg.connect(self.url, connect_timeout=5) as conn:
                yield conn
        except psycopg.Error as e:
            raise TreeUnavailable(str(e)) from e

    def _changes(self, conn) -> list[Changeset]:
        """The changesets, which must be just the ones this database has."""
        try:
            changes = load(self.changes_dir)
        except (MigrationError, OSError) as e:
            raise TreeUnavailable(str(e)) from e
        # the desktop app's record, or Liquibase's
        ours = conn.execute("SELECT to_regclass('migrations.applied') IS NOT NULL").fetchone()[0]
        applied = {i for (i,) in conn.execute("SELECT id FROM migrations.applied" if ours else
                                              "SELECT author || ':' || id FROM liquibase.databasechangelog")}
        if applied != {c.id for c in changes}:
            raise TreeUnavailable("The database isn't up to date with db/changes. Start cognate again.")
        return changes

    def status(self) -> dict:
        with self._connect() as conn:
            row = conn.execute(f"SELECT saved_at, replaced_at, replaced_counts FROM {STATE}").fetchone()
            saved_at, replaced_at, replaced = row or (None, None, None)
            return {"saved_at": saved_at and saved_at.isoformat(), "here": counts(conn),
                    "replaced": replaced_at and {"replaced_at": replaced_at.isoformat(), "counts": replaced}}

    def saved(self) -> None:
        with self._connect() as conn:
            conn.execute(f"INSERT INTO {STATE} (saved_at) VALUES (now()) ON CONFLICT (only_one) DO UPDATE SET saved_at = now()")

    def save(self):
        """A backup, as an open file to read and close."""
        out = tempfile.SpooledTemporaryFile(IN_MEMORY)
        try:
            with self._connect() as conn:
                changes = self._changes(conn)
                conn.rollback()
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                write(conn, out, changes)
            out.seek(0)
            return out
        except BaseException:
            out.close()
            raise

    def check(self, file) -> dict:
        with self._connect() as conn:
            changes = self._changes(conn)
        with opened(file, changes) as (_, m):
            return {"made_at": m["made_at"], "counts": m["counts"]}

    def restore(self, file, replace: bool) -> None:
        self._restore(lambda conn: file, replace, False)

    def switch_back(self) -> None:
        """Put back what the last restore replaced (and keep what is here now instead)."""
        def kept(conn):
            row = conn.execute(f"SELECT replaced_file FROM {STATE}").fetchone()
            if not row or row[0] is None:
                raise BackupError("There is no replaced tree to go back to.")
            return io.BytesIO(row[0])
        self._restore(kept, True, True)

    def _restore(self, file, replace: bool, switching_back: bool) -> None:
        import psycopg
        with self._connect() as conn:
            changes = self._changes(conn)
            try:
                restore(conn, file(conn), changes, replace, switching_back)
            except MigrationError as e:
                raise TreeUnavailable(str(e)) from e
            except psycopg.errors.LockNotAvailable:
                raise BackupError("cognate is busy with something else. Try again in a minute.") from None
        # Postgres works out how to search the new tables by itself, but not at once.
        with self._connect() as conn:
            conn.autocommit = True
            conn.execute("ANALYZE")
