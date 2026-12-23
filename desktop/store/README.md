# Microsoft Store submission

What goes into Partner Center, page by page. Drafted 2026-12-22 against Store Policies 7.20 and App
Developer Agreement 8.10. Nothing has been submitted. Microsoft's certification kit passes the package
(23 December 2026); its one optional complaint is that cognate starts other programs, which it has to.

## Before submitting

- [ ] WikiTree has answered about keeping copies ([ROADMAP](../../ROADMAP.md)).
- [ ] The repository is public: the listing and the AGPL both promise the source code.
- [ ] The app has a link to its source code and license.
- [ ] `version` in `package.json` is 1.0.0 or higher. The Store refuses packages starting with 0.
- [ ] The name is reserved, and `identityName`, `publisher` and `publisherDisplayName` in
  `electron-builder.store.yml` are the ones Partner Center shows under Product identity.
- [ ] [PRIVACY.md](../../PRIVACY.md) has a date and a contact, and still matches what the app does.
- [ ] Screenshots, made with made-up people (at least one is required, four or more recommended).

A reserved name is let go after three months without a submission.

## Pricing and availability

- Markets: all. Price: free. No trial.
- Audience: start with **Private audience** and a few testers, then go public. It can't be changed
  back from public to private.

## Properties

- Category: Lifestyle (check for a closer one in the list)
- Collects or transmits personal information: **Yes**, with PRIVACY.md. A desktop app must always have a policy.
- Website: https://github.com/savannaking/cognate
- Support contact: to be chosen. Microsoft may show the email address in the Store.

## Age ratings

A questionnaire. Relevant facts: no violence, sex, gambling, drugs or purchases; users can't talk to
each other or share content in the app; no location; it fetches public profiles from WikiTree.

## Packages

`npx electron-builder --win appx --x64 --config electron-builder.store.yml`. The Store signs it.

## Listing (English, United States)

**Name:** cognate

**Short description:** A family tree and DNA workbench that runs on your own computer.

**Description:**

> cognate is for people who use DNA to work on their family tree. It puts your tree and your DNA
> matches side by side, so you can trace a shared segment to the ancestors it came from.
>
> Start with yourself and your parents. Give the WikiTree ID of an ancestor who has died, and cognate
> brings in the rest of that line from WikiTree. Living people stay private, on your computer.
>
> Add DNA kits from GEDmatch, Ancestry, 23andMe, FamilyTreeDNA and MyHeritage, and load the segment
> files you have from GEDmatch, MyHeritage and 23andMe. Then paint matches on the chromosomes, see
> which copy of a chromosome each segment sits on, and work out which segments came down from which
> ancestor.
>
> Your tree and DNA data are stored on your own computer. There is no cognate account, no
> subscription and no advertising. Fetching people from WikiTree needs an internet connection.
>
> cognate is free, open source software. The source code is at https://github.com/savannaking/cognate.
>
> cognate is an independent project. It is not made or endorsed by WikiTree or by any DNA testing
> company; their names belong to them.

**Features:**

- One tree from WikiTree profiles and your own private people
- DNA kits from five testing sites, attached to the people who took them
- Chromosome painter
- Reconstructed ancestors, from the segments their descendants share
- Undo for changes to people and kits, for 90 days
- Save everything to one backup file, and restore it
- Works on your own computer, without an account

**Search terms:** genealogy, family tree, DNA matches, chromosome painter, WikiTree

**Additional license terms:** cognate is licensed under the GNU Affero General Public License,
version 3 or later: https://www.gnu.org/licenses/agpl-3.0.html. The source code is at
https://github.com/savannaking/cognate. (This box matters: left empty, Microsoft's standard license
applies, and that one forbids copying and sharing the app.)

## Submission options

**Why the app needs `runFullTrust`:** cognate is a desktop (Win32) app built with Electron. It starts
its own copies of PostgreSQL and Python, which are in the package, to store the user's family tree
in the user's own folder. They run as the user, need no administrator rights, install no service or
driver, and accept connections from the same computer only.

**Notes for certification:** No account is needed. The first start creates a database and can take up
to a minute. To try it: Add yourself, enter any name, Add me; then DNA tests in the top bar. Signing in to
WikiTree is optional, and everything else works without it. Uninstalling leaves the user's family tree in
`%USERPROFILE%\cognate-data` on purpose; the privacy policy says how to delete it.
