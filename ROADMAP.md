# Roadmap

## Before cognate is shared

- [ ] **WikiTree fetching.** Get profiles from the WikiTree API as they are needed. Until then a
  new install opens to an empty tree. First read WikiTree's app policies (Help:App_Policies)
  and check that their login works with an app running on someone's own computer.
- [ ] **Backups.** People will enter family data that exists nowhere else, so they need a backup
  and a way to restore it that don't involve a terminal.
- [ ] **Lock down the local API.** dna-api has no login and answers any `Host` header, so a
  malicious web page could reach it through the browser. Check the host and require a secret
  that only the app knows. The app's own pages need the same check.

## Installer

- [x] Windows desktop app, with no Docker to install ([desktop](desktop)).
- [ ] An icon of its own.
- [ ] Publish it without the "Windows protected your PC" warning (Microsoft Store).
- [ ] Mac version (needs an Apple Developer membership and someone with a Mac to test it).

## Later

- [ ] Sync with WikiTree, which stays the source of truth for people who have died.
- [ ] Tree check: compare shared DNA with what the tree predicts.
