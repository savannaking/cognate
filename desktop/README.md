# desktop

cognate as an ordinary Windows app: an installer, a window, and no Docker. It runs the same
`dna-api`, `tree-app` and `db/changes` as the Docker setup, with a Postgres and a Python of its own.

`src/main.js` is the Electron window. `src/backend.js` starts Postgres, applies any new
changesets (`backend/migrate.py`, which reads the same files as Liquibase), then starts dna-api
(`backend/serve.py`) and tree-app, and stops them all when the window closes. Everything
listens on 127.0.0.1 only, on ports that are free at the time. Each start makes up two secrets:
dna-api answers only tree-app, and tree-app (`tree-app/proxy.ts`) only the app's own window, so its
address shows nothing in a browser. A program running as the same Windows user can still read
the data folder.

The family tree is in `cognate-data` in the person's own folder (`%USERPROFILE%`), apart from the Docker setup's.
It was in `%LOCALAPPDATA%` up to 0.8.0, and is moved from there. A Store app gets a private copy of AppData that
Windows deletes with the app, so the tree must not be in it. Updating
and uninstalling leave it alone. `logs\` in there has what each program said in the latest start.
`COGNATE_DATA_DIR` puts it somewhere else.

To start over with an empty tree, close cognate and delete that folder: the tree in it is gone for
good. A tree from before 0.6.0 can't be opened by later versions, which say so and leave it as it is.

## Microsoft Store

`electron-builder.store.yml` builds the same app as a Store package. `.github/workflows/store.yml` installs it
next to the ordinary version and checks that both open one tree and that uninstalling leaves it
(`test/store.mjs`). [`store/README.md`](store/README.md) has the listing and what is left to do.

## Updates

Each time it opens, the ordinary version looks at the newest release on GitHub (`src/updates.js`, with
[electron-updater](https://www.electron.build/auto-update)). A newer one is downloaded in the background, and
cognate then asks whether to restart now or install it on closing. **Help > Check for updates** looks at
any time, and `logs\updates.log` in the data folder says what happened. The Store updates its own version.

A release needs `latest.yml` and the `.blockmap` beside the installer, and must not be a pre-release, or
nobody is offered it. The installer isn't signed: what vouches for an update is that it comes from this
repository's releases over HTTPS and matches the checksum there. Versions before 0.9.0 don't update themselves.

## Build it

On Windows, with Node 22 and Visual Studio's C++ tools:

```powershell
npm ci
npm run assemble     # collects Postgres, Python, dna-api and the built tree-app in payload\
npm run dist         # dist\cognate-setup-<version>.exe
```

GitHub does this for every push to `main` that changes the app (`.github/workflows/desktop.yml`), then
installs, uses, updates and removes the result (`test/windows.mjs`). A new
`version` in `package.json` also puts the installer on the Releases page, and everyone who has cognate is offered it.

`npm test` runs `src/backend.js` on its own, also on Linux and Mac; `test/backend.test.mjs`
says what it needs. `python -m pytest test` checks `migrate.py`.

A changeset in `db/changes` can use only the parts of Liquibase's format that `migrate.py`
reads. It stops with an error at anything else.
