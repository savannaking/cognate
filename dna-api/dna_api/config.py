"""Settings, all from environment variables so no private paths or passwords live in the repo.

DNA_API_CACHE_SECONDS how long the family tree above the kits is kept before re-reading
                      (default 3600; changed kits, private people or overrides are picked up straight away)
DNA_API_DATABASE_URL  if set, a libpq connection string for the tree database (needs psycopg);
                      otherwise queries go through `docker exec` into the container below
DNA_API_DB_CONTAINER  docker container of the tree database (default: cognate-db)
DNA_API_DB_USER       (default: tree)
DNA_API_DB_NAME       (default: tree)
DNA_API_WIKITREE_URL  the WikiTree API that people who have died are fetched from
                      (default https://api.wikitree.com/api.php; set but empty: nothing is fetched)
DNA_API_CHANGES_DIR   the folder with the database's changesets, which restoring a backup needs
                      (default: db/changes beside dna-api)
DNA_API_HOSTS         names this API may be called by besides localhost and 127.0.0.1, with commas
                      between them (guard.py; Docker's is "api")
DNA_API_SECRET        if set, every request must have it in x-cognate-secret (guard.py; the desktop
                      app sets it)
"""
import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    cache_seconds: int = field(default_factory=lambda: int(os.environ.get("DNA_API_CACHE_SECONDS", "3600")))
    database_url: str | None = field(default_factory=lambda: os.environ.get("DNA_API_DATABASE_URL") or None)
    db_container: str = field(default_factory=lambda: os.environ.get("DNA_API_DB_CONTAINER", "cognate-db"))
    db_user: str = field(default_factory=lambda: os.environ.get("DNA_API_DB_USER", "tree"))
    db_name: str = field(default_factory=lambda: os.environ.get("DNA_API_DB_NAME", "tree"))
    wikitree_url: str = field(default_factory=lambda: os.environ.get(
        "DNA_API_WIKITREE_URL", "https://api.wikitree.com/api.php"))
    changes_dir: Path = field(default_factory=lambda: Path(
        os.environ.get("DNA_API_CHANGES_DIR") or Path(__file__).resolve().parents[2] / "db" / "changes"))
    hosts: frozenset[str] = field(default_factory=lambda: frozenset(
        h.strip().lower() for h in os.environ.get("DNA_API_HOSTS", "").split(",") if h.strip()))
    secret: str | None = field(default_factory=lambda: os.environ.get("DNA_API_SECRET") or None)
