"""Brings the desktop app's database up to date: applies the files in db/changes that it
doesn't have yet, in filename order, each changeset in a transaction of its own.

The Docker setup does this with Liquibase, which needs Java. This reads the same files
(dna_api/migrations.py). What has been applied is recorded in migrations.applied.

    python migrate.py <folder with the changes>      (DNA_API_DATABASE_URL says which database;
                                                      COGNATE_CREATE_FROM, a database on the same
                                                      server, creates it first if it isn't there)
"""
import os
import sys
from pathlib import Path

from dna_api.migrations import MigrationError, OldTree, apply, load, pending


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
                    apply(conn, c)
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
