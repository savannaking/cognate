# Roadmap

## Before cognate is shared

- [x] **WikiTree fetching.** People who have died, and their ancestors, come from the WikiTree
  API, and are refreshed when you ask. Someone signed in also gets the living relatives they can read there.
- [ ] **Ask WikiTree about keeping copies.** Their app policies
  (https://www.wikitree.com/wiki/Help:App_Policies) say external websites must not keep API data
  after the user's session. cognate is a program on someone's own computer, not a website, but it
  does keep copies, so ask in the WikiTree Apps group before sharing it.
- [x] **Backups.** Save everything to one file, and restore it, from the app.
- [x] **Lock down the local API.** dna-api and tree-app refuse requests from other web pages, and
  the desktop app's answer only its own window.
- [x] **Undo.** Anything added, edited, merged or deleted can be undone for 90 days, right after it
  or from Recent changes. Segment uploads can't be yet.

## Installer

- [x] Windows desktop app, with no Docker to install ([desktop](desktop)).
- [x] An icon of its own.
- [x] Updates itself: asks to install a new version when there is one.
- [ ] Publish it without the "Windows protected your PC" warning, in the Microsoft Store.
  What is ready and what is left is in [desktop/store](desktop/store/README.md).
- [ ] Mac version (needs an Apple Developer membership and someone with a Mac to test it).

## Later

- [ ] Backups that happen by themselves, or go straight to cloud storage.
- [ ] Tree check: compare shared DNA with what the tree predicts.
