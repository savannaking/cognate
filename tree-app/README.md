# tree-app

The web front end. Everything about people and kits goes through dna-api (`lib/api.ts`);
marriages, WikiTree categories and the count on the home page are read from Postgres directly
(`lib/people.ts`).

- **Search** (`/`): by surname, given name, birth years and place, over the WikiTree data and
  the private people together. A WikiTree ID goes straight to the profile.
- **Profiles** (`/person/<id>`): parents, spouses, children, siblings, kits, haplogroups and
  tags. *Edit details* changes a private person's details and parents. For someone from WikiTree
  only the parents can be changed, and that is recorded as a parent override. *Add notes* puts
  private notes on anyone, people from WikiTree included; they are kept only here.
- **Pedigree** (`/person/<id>/tree?g=6`): 3 to 8 generations. Someone who fills several places
  shows ×N.
- **Relationships** (`/relationships`): every independent way two people are related, and how
  complete each tree is by generation.
- **Merge** (`/merge`): a private profile entered twice, merged into the one that stays.
- **DNA tests** (`/dna`): kits by tag, surname or descent; matches and shared segments; what is
  still to compare; uploading segment files; the chromosome painter.
- **Reconstructed ancestors, chromosomes by side**: from a tester's page.

## Working on it

`..\start.ps1 -Dev` runs `next dev` on this folder with hot reload. Outside Docker:
`npm ci`, then `npm run dev` (port 3110), with `DNA_API_URL` and `DATABASE_URL` set if the
defaults in `lib/api.ts` and `lib/db.ts` don't fit.
