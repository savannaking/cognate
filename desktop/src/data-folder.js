// Where the family tree is kept, and moving one there from where versions up to 0.6.0 kept it.
const fs = require("node:fs");
const path = require("node:path");

// database/ goes last on the way in and first on the way back: whichever folder has it has the
// tree, also when a move was cut off halfway.
const PARTS = ["settings.json", "database"];

function movePart(from, to, part) {
  if (fs.existsSync(path.join(from, part))) fs.renameSync(path.join(from, part), path.join(to, part));
}

/** Moves the tree in `before` to `now`, unless `now` has one. Says whether it moved anything. */
function moveTree(before, now) {
  if (!fs.existsSync(path.join(before, "database")) || fs.existsSync(path.join(now, "database"))) return false;
  fs.mkdirSync(now, { recursive: true });
  for (const part of PARTS) movePart(before, now, part);
  return true;
}

/** Undoes moveTree, for a tree this version can't open: the version that can looks in `before`. */
function moveTreeBack(before, now) {
  for (const part of [...PARTS].reverse()) movePart(now, before, part);
}

module.exports = { moveTree, moveTreeBack };
