# db

The schema of the tree database (`cognate-db`: the `wikitree` and `dna` schemas), as
Liquibase changesets in plain SQL. Every change to the schema is a file in `changes/`, applied
once, in filename order. Liquibase records what it has applied, and when, in the database's
`liquibase` schema (`databasechangelog`).

`changes/0001_schema.sql` is the starting schema; files after it change it step by step. (It is
the first sixteen changesets folded into one, for 0.6.0. A database from before that is refused,
and nothing in it is touched.) `dna.tree_checks` and `dna.ancestor_categories` have no feature
using them yet. A new table that refers to a person must be handled in `dna.merge_people` and
`wikitree.move_person`.

Liquibase runs in Docker (`cognate-liquibase:5.0.5`, built from the `Dockerfile` here the first
time `lb.ps1` runs: Liquibase 5 no longer ships the Postgres driver), so Java isn't needed.

## Commands

```powershell
db\lb.ps1 status --verbose     # changesets not yet applied
db\lb.ps1 update               # apply them
db\lb.ps1 history              # what has been applied, and when
db\check-drift.ps1             # does the live database match the changelog?
```

`check-drift.ps1` builds a scratch database from `changes/` in a throwaway container and
compares its schema with the live one, object by object. It prints `No drift.` or each
object that differs: something in the live database no changeset made (a change made by hand
in psql or a GUI), or a changeset the live database doesn't have yet. Data is never compared.

`start.ps1` applies waiting changesets on every start: the `migrate`
service in `docker-compose.yml` runs `update` with this folder's `liquibase.properties`, and
dna-api and the app don't start if a changeset fails. So don't leave a half-written changeset
in `changes/` across a restart. (`init/` holds the one thing Liquibase can't do for itself: the
postgres image runs it when it first creates the database.)

## Making a change

Add the next file in `changes/`, like `0002_what_it_does.sql`:

```sql
--liquibase formatted sql

--changeset cognate:0002-1-what-it-does splitStatements:false stripComments:false
--comment: One line on what and why
ALTER TABLE dna.kits ADD COLUMN something text;
```

then `db\lb.ps1 update`. Never edit a changeset that has been applied: Liquibase checks each
one's checksum and refuses to run if one changed. Change it with a new changeset instead. Backups depend on this too: restoring one drops the `dna` and
`wikitree` schemas and runs the changesets again, in one transaction, up to where the file was made. So
a changeset may touch only those two schemas, and must be able to run in a transaction.

- `splitStatements:false` sends the changeset to Postgres as one script, so `$$` function
  bodies are safe; `stripComments:false` keeps `--` comments inside them (Liquibase strips
  them otherwise).
- A changeset that should only run when something holds can say so, as 0001 does:
  `--preconditions onFail:HALT onFailMessage:"..."` then `--precondition-sql-check expectedResult:0 SELECT ...`.

A change tried out by hand first is fine: `check-drift.ps1` shows it; write it up as a
changeset, then `db\lb.ps1 changelog-sync` records it as applied without running it again.
