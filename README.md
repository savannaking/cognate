# cognate

A family tree and DNA workbench that runs on your own computer. It keeps the people WikiTree
can't hold, usually living testers and their parents, as a private layer over WikiTree data,
and reads the two as one tree. DNA kits from GEDmatch, Ancestry, 23andMe, FTDNA and
MyHeritage belong to people in that tree, so the segments they share can be traced to the
ancestors they came from.

| folder | what it is |
|---|---|
| [`tree-app`](tree-app) | the web app (Next.js) |
| [`dna-api`](dna-api) | the API everything about people and kits goes through (FastAPI); [`openapi.yaml`](dna-api/openapi.yaml) is the contract |
| [`db`](db) | the Postgres schema, as Liquibase changesets |
| [`desktop`](desktop) | the Windows app: the three above in an installer, without Docker |

## Run it

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/). On Windows:

```powershell
powershell -File start.ps1            # build what changed, start everything, open the app
powershell -File start.ps1 -NoBuild   # start the last build
powershell -File start.ps1 -Dev       # hot reload while working on the code
```

Anywhere else: `docker compose up -d --build`, then open http://localhost:3110.

The first start creates an empty database and applies the schema. The app is published on
127.0.0.1:3110 only; with `-Dev`, dna-api (8010) and Postgres (5434) are too. Set
`COGNATE_APP_PORT`, `COGNATE_API_PORT` or `COGNATE_DB_PORT` to move one. `docker compose down`
stops it all and keeps the data, which lives in the Docker volume `cognate_pgdata`. `docker compose
down -v` deletes that volume, and your tree with it.

## Start a tree

1. **Add yourself**, and your parents with you or later. Living people are private and get a
   made-up ID like `Tester-0001` (WikiTree never issues a number with a leading zero). Add people
   who have died on WikiTree, then enter their WikiTree ID as the parent here.
2. **Add DNA kit** from their page, and tick that it is in your own account if it is.
3. **DNA tests > Upload segment file**: a GEDmatch segment download, a MyHeritage match page's
   segments, or a saved 23andMe comparison page.
4. From a tester's page: paint their matches on the chromosomes, reconstruct ancestors, and see
   which copy of a chromosome each segment sits on.

## People from WikiTree

Add someone who has died by their WikiTree ID, usually as a parent, and their public profile and
all their ancestors on WikiTree are copied here in the background, a generation at a time. For a
long pedigree that takes several minutes; closed halfway, it goes on when cognate is next open.
After that they are fetched again only when you ask: **Refresh from WikiTree** on the start page and
the WikiTree page does everyone, and Refresh on a profile does that person and their ancestors. Lines
that have grown on WikiTree are followed. Biographies stay on WikiTree. Only the IDs being asked for, and the app's
name, are sent to WikiTree: nothing about your private people or your DNA.

If you have a WikiTree account you can also **sign in** (on WikiTree's own page: cognate never sees
the password). It then gets you, the living relatives whose profiles have you on their Trusted List,
and everyone above them. Living people are kept as private people, on this computer only, and what
you entered about them yourself is never changed. People you had already entered are recognised
rather than added again. The login lasts until cognate is closed; refreshing people who
have died doesn't need it.

## Backups

**Backup > Save a backup** puts everything in one zip file, to keep wherever you like. Nothing is
backed up unless you do. The file isn't encrypted, and has living people's details and DNA matches
in it, so keep it private. Inside is a CSV for each table, readable without cognate.

**Restore a backup**, on the same page, replaces everything in cognate with what is in the file. It
works on another computer and in newer versions of cognate. The tree it replaced is kept until the
next restore, so you can switch back.

[ROADMAP.md](ROADMAP.md) lists what comes next.

Your tree and your DNA data are only in the database, never in this repository.

## License

[AGPL-3.0-or-later](LICENSE). You can use, change and share cognate, and build on it in other
open source projects. If you distribute a version of it, or let people use one over a network,
you have to offer them its source code under the same license.
