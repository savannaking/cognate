"""Brings the desktop app's database up to date: applies the files in db/changes that it
doesn't have yet, in filename order, each changeset in a transaction of its own.

The Docker setup does this with Liquibase, which needs Java. This reads the same files, and
only the parts of Liquibase's SQL format they use; anything else in one stops with an error
instead of being skipped. What has been applied is recorded in migrations.applied.

    python migrate.py <folder with the changes>      (DNA_API_DATABASE_URL says which database;
                                                      COGNATE_CREATE_FROM, a database on the same
                                                      server, creates it first if it isn't there)
"""
import hashlib
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

HEADER = "--liquibase formatted sql"
CHANGESET = re.compile(r"^--changeset\s+(\S+:\S+)((?:\s+\w+:\S+)*)\s*$")
PRECONDITIONS = re.compile(r'^--preconditions onFail:HALT(?: onFailMessage:"([^"]+)")?\s*$')
SQL_CHECK = re.compile(r"^--precondition-sql-check\s+expectedResult:(\S+)\s+(.+)$")
DIRECTIVE = re.compile(r"^--\s*(changeset|rollback|preconditions?\b|precondition-|property|include|validCheckSum|ignoreLines)", re.I)
ATTRS = {"splitStatements:false", "stripComments:false"}


class MigrationError(Exception):
    pass


class OldTree(MigrationError):
    """The tree in this database is from before the starting schema of today. The message is
    for the person whose tree it is; src/backend.js shows it as it is (exit code 3)."""

    def __init__(self):
        super().__init__(
            "The family tree on this computer was made by a version of cognate from before 0.6.0, and "
            "this version can't open it. Nothing in it has been changed.\n\n"
            "To go on using that tree, install cognate 0.5.0 again.\n\n"
            "To start with an empty tree, delete the folder named below and open cognate again. "
            "That deletes the old tree for good.")


@dataclass
class Changeset:
    id: str
    lines: list[str] = field(default_factory=list)
    checks: list[tuple[str, str]] = field(default_factory=list)
    refusal: str | None = None      # what to say when a check fails

    @property
    def sql(self) -> str:
        return "\n".join(self.lines).strip() + "\n"

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode()).hexdigest()


def parse(text: str, name: str) -> list[Changeset]:
    # Windows checkouts have CRLF line ends; the checksum must not depend on that.
    lines = text.lstrip("\ufeff").replace("\r\n", "\n").split("\n")
    if lines[0].strip() != HEADER:
        raise MigrationError(f"{name} doesn't start with '{HEADER}'")
    out: list[Changeset] = []
    for n, line in enumerate(lines[1:], start=2):
        if m := CHANGESET.match(line):
            if unknown := set(m[2].split()) ^ ATTRS:
                raise MigrationError(f"{name}:{n}: a changeset needs exactly {sorted(ATTRS)}, not {sorted(unknown)}")
            out.append(Changeset(m[1]))
        elif (m := PRECONDITIONS.match(line)) and out:
            out[-1].refusal = m[1]
        elif (m := SQL_CHECK.match(line)) and out:
            out[-1].checks.append((m[1], m[2]))
        elif DIRECTIVE.match(line):
            raise MigrationError(f"{name}:{n}: not supported by the desktop app: {line.strip()}")
        elif out:
            out[-1].lines.append(line)
        elif line.strip() and not line.startswith("--"):
            raise MigrationError(f"{name}:{n}: SQL before the first changeset")
    if not out:
        raise MigrationError(f"{name} has no changeset")
    return out


def load(folder: Path) -> list[Changeset]:
    files = sorted(folder.glob("*.sql"))
    if not files:
        raise MigrationError(f"no changes in {folder}")
    found = [c for f in files for c in parse(f.read_text(encoding="utf-8"), f.name)]
    ids = [c.id for c in found]
    if twice := {i for i in ids if ids.count(i) > 1}:
        raise MigrationError(f"used by more than one changeset: {sorted(twice)}")
    return found


def pending(changes: list[Changeset], applied: dict[str, str]) -> list[Changeset]:
    if applied and changes[0].id not in applied:    # every tree begins with the first one
        raise OldTree
    if newer := applied.keys() - {c.id for c in changes}:
        raise MigrationError("This tree was last opened with a newer version of cognate. "
                             f"Install that version again to open it. (Unknown here: {sorted(newer)})")
    for c in changes:
        if applied.get(c.id, c.checksum) != c.checksum:
            raise MigrationError(f"{c.id} is not the change that was applied to this database")
    return [c for c in changes if c.id not in applied]


def create_database(server_url: str, name: str):
    """Makes the empty database the first time. A new cluster has only Postgres's own."""
    import psycopg
    from psycopg import sql

    with psycopg.connect(server_url, autocommit=True) as conn:
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone():
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))


def migrate(url: str, folder: Path) -> list[str]:
    import psycopg

    changes = load(folder)
    done = []
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(hashtext('cognate.migrate'))")
        conn.execute("CREATE SCHEMA IF NOT EXISTS migrations")
        conn.execute("""CREATE TABLE IF NOT EXISTS migrations.applied (
                            id text PRIMARY KEY, checksum text NOT NULL,
                            applied_at timestamptz NOT NULL DEFAULT now())""")
        applied = dict(conn.execute("SELECT id, checksum FROM migrations.applied").fetchall())
        for c in pending(changes, applied):
            try:
                with conn.transaction():
                    for expected, query in c.checks:
                        got = conn.execute(query).fetchone()
                        if got is None or str(got[0]) != expected:
                            raise MigrationError(c.refusal or f"{c.id}: expected {expected} from: {query}")
                    conn.execute(c.sql)
                    conn.execute("INSERT INTO migrations.applied (id, checksum) VALUES (%s, %s)",
                                 (c.id, c.checksum))
            except psycopg.Error as e:
                raise MigrationError(f"{c.id}: {e}") from e
            done.append(c.id)
    return done


if __name__ == "__main__":
    try:
        if server := os.environ.get("COGNATE_CREATE_FROM"):
            create_database(server, os.environ["DNA_API_DATABASE_URL"].rsplit("/", 1)[1])
        for change in migrate(os.environ["DNA_API_DATABASE_URL"], Path(sys.argv[1])):
            print("applied", change)
    except OldTree as err:
        print(err, file=sys.stderr)
        sys.exit(3)
    except MigrationError as err:
        print(err, file=sys.stderr)
        sys.exit(1)
