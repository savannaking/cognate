# Roadmap

## Before cognate is shared

- [x] **WikiTree fetching.** People who have died, and their ancestors, come from the WikiTree
  API and are refreshed daily. Someone signed in also gets the living relatives they can read there.
- [ ] **Ask WikiTree about keeping copies.** Their app policies
  (https://www.wikitree.com/wiki/Help:App_Policies) say external websites must not keep API data
  after the user's session. cognate is a program on someone's own computer, not a website, but it
  does keep copies, so ask in the WikiTree Apps group before sharing it.
- [ ] **Backups.** People will enter family data that exists nowhere else, so they need a backup
  and a way to restore it that don't involve a terminal.
- [ ] **Lock down the local API.** dna-api has no login and answers any `Host` header, so a
  malicious web page could reach it through the browser. Check the host and require a secret
  that only the app knows. The app's own pages need the same check.
- [ ] **Undo.** Deleting or merging a private person, or changing their parents, can't be taken
  back from the app yet. (A merge does keep the rows it changed, in `dna.person_merges`.)

## Installer

- [x] Windows desktop app, with no Docker to install ([desktop](desktop)).
- [x] An icon of its own.
- [ ] Publish it without the "Windows protected your PC" warning (Microsoft Store).
- [ ] Mac version (needs an Apple Developer membership and someone with a Mac to test it).

## Later

- [ ] Tree check: compare shared DNA with what the tree predicts.
