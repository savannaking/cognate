# cognate

A local family tree (WikiTree data plus private people) with DNA kits and shared segments.
Read [README.md](README.md) for what it does and how it runs.

- `tree-app` (Next.js) reads and changes people and kits only through `dna-api` (FastAPI).
  The exceptions, marriages and WikiTree categories, are direct SQL in `tree-app/lib/people.ts`.
- `dna-api/openapi.yaml` is written by hand and is the contract. Change it together with the
  route in `dna_api/app.py`; `tests/test_spec_matches.py` fails if they differ.
- The schema changes only through a new file in `db/changes/` (see `db/README.md`). Never edit
  a changeset that has been applied to a database someone uses, and never fold them together:
  restoring an old backup runs them again (`dna_api/backup.py`). So each must be able to run in a
  transaction and touch only the `dna` and `wikitree` schemas.
- A new table that refers to a person must also be handled in `dna.merge_people` and
  `wikitree.move_person`.
- A new table that people change in the app must be added to `dna.change_tables()` and given the
  `record_change` trigger (`dna.record_change` in `db/changes/0001_schema.sql`), and its route to `dna_api/changes.py`, or it
  can't be undone. In tree-app, wrap what one action does in `change()` (`lib/change.ts`).
- There is no login: `dna_api/guard.py` and `tree-app/proxy.ts` refuse what other web pages send.
  Call dna-api only from tree-app's server, with `api()` or `apiHeaders()` (`lib/api.ts`); in tests
  use `TestClient(app, base_url="http://localhost")`.
- People from WikiTree are fetched only by the worker in `dna_api/sync.py`, never while a request
  waits, and saved only by `wikitree.save_profiles`. Tests never call the real WikiTree.

## Rules

- **No real people, kits or DNA data** in code, tests, examples, comments or commit messages.
  Use made-up ones (`Tester-1`, `Example-101`, `A100001`).
- WikiTree is the source of truth for people who have died; private rows are for the living,
  and for anyone WikiTree doesn't have. Rows from WikiTree are never edited here.
- cM from different testing sites are never added together: their genetic maps differ.
- A pair counts as compared only if its segments are stored or its total is 0. A total with no
  segments does not say where the two share DNA.

## Checks

```bash
cd dna-api && python -m pip install -e ".[dev,postgres]" && python -m pytest
cd tree-app && npm ci && npm run typecheck && npm run build
```

`test_merge_sql.py`, `test_sides_sql.py` and `test_wikitree_sql.py` run only when `DNA_TEST_DATABASE_URL` names a
scratch database built from `db/changes`. Never point it at a real one.
