# dna-api

The local API behind tree-app: people, kits, comparisons, and what can be worked out from
them. [`openapi.yaml`](openapi.yaml) is the contract, written by hand, and
`tests/test_spec_matches.py` holds the routes to it. The database's schema is in
[`../db`](../db).

It runs in Docker with the rest of the stack (`../start.ps1`) and reloads when its code
changes. To run it outside Docker:

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev,postgres]"
.venv/Scripts/python -m uvicorn dna_api.app:app --host 127.0.0.1 --port 8010
```

Settings are environment variables, listed in [`dna_api/config.py`](dna_api/config.py). Most
responses are CSV; send `Accept: application/json` for a JSON array of objects instead.

It has no login, so [`dna_api/guard.py`](dna_api/guard.py) refuses what a web page in someone's
browser could send: a request to any name but this computer's, or one a browser says came from
another page. In the desktop app every request also needs a secret made up at that start.

## People as one tree

The `wikitree` schema holds the WikiTree data (`person`, `marriage`, categories), the private
people (`tree_private`) and the parent overrides (`tree_parent_overrides`: parent links made
on WikiTree that the WikiTree data here doesn't have yet). SQL functions (`tree_person`,
`tree_ancestry`, `tree_children`, `tree_descendants`) read the three as one tree. A private copy
of someone hides their WikiTree row. Made-up IDs have a leading zero in the number
(`Tester-0001`), which WikiTree never issues.

## Fetching from WikiTree

[`dna_api/sync.py`](dna_api/sync.py) runs one background thread that works through a queue in
the database (`wikitree.fetch_jobs`); [`dna_api/wikitree_api.py`](dna_api/wikitree_api.py) talks
to the WikiTree API.

- **Someone who has died is added** (addPrivatePerson, or an update or rename that makes a private
  row one) under a real WikiTree ID: they are fetched, and then
  their ancestors as far back as WikiTree has them: the parents that someone here has and who
  aren't here themselves, until there are none. That way nobody is fetched twice where lines meet,
  and a fetch that was cut off goes on from what is here. The private row is only a stand-in.
  When the profile arrives it is deleted, and its kits, tags and children move to the profile.
  A parent entered on it that WikiTree lacks becomes a parent override. Its notes become
  the notes on the profile (`wikitree.person_notes`). The row is kept as it was in
  `wikitree.replaced_standins`.
- **Somebody asks for a refresh**, of everyone in `wikitree.person` (`refreshWikiTree`) or of one
  person and their ancestors (`fetchPersonFromWikiTree`): `getPeople`, 200 at a time. Nothing is
  refreshed by itself. Parents newly given on
  WikiTree are then followed as far as they go. Someone WikiTree no longer shows is kept as they were. Profiles
  merged or renamed on WikiTree are followed, with everything attached to them.
- **Someone signs in** (`signInToWikiTree`, then `fetchMyFamily`): they and everyone above them. The
  living go into `wikitree.tree_private` by `wikitree.save_people`, with what WikiTree said in
  `wt_said`: a detail that differs from it was entered here and is left alone. A parent entered
  under a made-up ID takes on the WikiTree one if they are the same parent of the same person and
  have the same surname at birth. A living parent of someone who has died is linked by a parent
  override. The login is a cookie, kept in memory only; in the desktop app it comes from the
  sign-in window (`desktop/src/sign-in.js`), elsewhere from exchanging the authcode, which hasn't
  been tried on the real WikiTree.
- **People added go first**: a long fetch lets a newer one in between two requests.
- **Not hammering**: one request at a time, at least 2 seconds apart, so at most 30 a minute
  where WikiTree allows 200. When it can't be reached a job tries again after 1, 5, 15, 60 and 180
  minutes, then waits until somebody asks again.

Set `DNA_API_WIKITREE_URL` to nothing to turn it off.

## Kits

A kit is one DNA test on one site. One test uploaded to two sites is two kits on the same
person. A kit always belongs to a person, who is entered first; the tester's name, sex and
tags are the person's. Each site keeps its own fields:

| site | fields |
|---|---|
| GEDmatch | `ged_id` (required) |
| Ancestry | `ancestry_id`: the UUID in an Ancestry match page's URL |
| 23andMe | `y_haplogroup`, `mt_haplogroup` |
| FTDNA | `ftdna_kit`, `y_haplogroup`, `mt_haplogroup` |
| MyHeritage | `mh_id` |

GEDmatch kits are named by their GEDmatch number, any other kit by its `kit_id`. `managed` marks
a test in your own account on its site, which is what lets a comparison be run from it.

Comparisons are stored for GEDmatch, MyHeritage and 23andMe, and only between kits on the same
site. The sites measure cM on different genetic maps, so their cM are never added together;
where a pair matched on more than one site it is counted once. Positions are GRCh37 on all
three, so the segments themselves line up. [`segment_file.py`](dna_api/segment_file.py)
describes the files `importSegments` reads.

## Merging a duplicate profile

For one person entered twice: a private profile merged into the one that stays, which can be
private or from WikiTree (two WikiTree profiles are merged on WikiTree). `previewMerge` shows
both sides; `mergePeople` refuses until each real disagreement is decided with `take=` or
`keep=`, then `dna.merge_people` (db/changes/0009, replaced in 0011) moves everything in one transaction and
keeps every row it changed, as it was, in `dna.person_merges`.

## Undo

Every change to people and kits made through the API is recorded row by row, as it was before and
after, by triggers in the database (`dna.record_change`), and kept 90 days: `listChanges`,
`undoChange`, `redoChange`. Requests with the same `X-Change-Id` header are one change; tree-app sends
one per form. An undo puts back only what the change did, keeps anything else that has happened to
those rows since, and is refused, saying why, when what it did has been built on. Not recorded: what
comes from WikiTree, segment imports and reconstructions ([`dna_api/changes.py`](dna_api/changes.py)
lists what is).

## Which copy a segment sits on, from the comparisons that found nothing

A tester has two copies of every chromosome, one from each parent. Two matches who both share
a stretch of one chromosome with the tester are on the same copy if they share that stretch
with each other, and on **opposite** copies if they were compared and share nothing there. The
second statement is the one worth having: a comparison that came back empty is usually filed
away and forgotten, and it cannot be faked by endogamy, while two matches from an endogamous population
sharing DNA with each other is cheap and often about a line of their own.

`reconstructAncestors` works this out for every pair of overlapping segments and stores it
(`dna.segment_sides`); `segmentSides` (`/people/{id}/segment-sides`) reads it
back and the chromosome painter colours by it. [`dna_api/sides.py`](dna_api/sides.py) has the
whole argument. In short:

- The statements are chained with parity union-find, which sorts each chromosome's matches
  into clusters of two copies: `3a` and `3b` are the two copies one cluster covers. A whole
  chromosome is solved at once, since a copy does not change hands along one.
- The node is a segment, not a person, so a match related on both sides has their two
  segments sorted separately instead of being forced onto one copy.
- A cluster takes a side from any member already placed on a parent (a tested parent, or an
  ancestor the walk reached above one), and that one anchor names both copies.
- `min_overlap` (default 10 cM) is how long an overlap must be before "no match" counts for
  anything: below it the two could share the stretch and have no row to show for it. The
  length is estimated from each segment's own cM per base, the smaller estimate taken. The
  sites' own floors are lower (about 7 cM on GEDmatch, 8 on MyHeritage), but a stretch that
  only just clears one is where the reading is least dependable, and the sides read off 8 cM
  overlaps were the doubtful ones in practice.
- Opposite statements are applied first and a same-copy statement only where it does not
  contradict one, so the negative evidence wins. A segment whose chain to its anchor leans on
  a same-copy statement is `soft` rather than `firm`, and comes out provisional.
- Statements that cannot all be true are recorded rather than resolved
  (`dna.side_conflicts`, `sideConflicts`, listed on the chromosomes-by-side page). One of
  them is wrong: a segment that is identical by state, two readings merged into one row, a
  kit holding more than one person, or a match on the wrong side of the tree.

A segment the walk up the tree could not place at all, but whose cluster was anchored, is
assigned to that parent with method `side` — negative evidence, like `copy`.

`sideEvidence` (`/people/{id}/side-evidence`, "What put a segment on a copy" in the app)
lists the statements themselves, one row per compared pair of overlapping segments, with
what their comparison said and whether it was applied. That is how a surprising side gets
checked.

**What "compared" has to mean.** Every conclusion drawn from *not* sharing a stretch rests on
the segments being known. A pair with a total and no segments stored — read off a matrix or a
match list, never downloaded — is not that: they do share DNA, and where is exactly what has
not been looked at. So a pair counts as compared only when its segments are stored or its
total is 0 (as `settled_pairs` already had it). The same correction applies to the older
`parent` rule, where it means a tested parent known only by a total no longer rules their own
side out.

## Test

```bash
.venv/Scripts/python -m pytest
```

The tests that run SQL against a real database (`test_merge_sql.py`, `test_sides_sql.py`) are
skipped unless `DNA_TEST_DATABASE_URL` names an empty database built from `db/changes`, which
must never be your real database: each test runs in a transaction and rolls it back.
