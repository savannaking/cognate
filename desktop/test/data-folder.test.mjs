import assert from "node:assert/strict";
import fs from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";

const { moveTree, moveTreeBack } = createRequire(import.meta.url)("../src/data-folder.js");

function folders(where) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "cognate-move-"));
  const [before, now] = [path.join(root, "before"), path.join(root, "now")];
  for (const [dir, tree] of Object.entries(where)) {
    fs.mkdirSync(path.join(root, dir, "database"), { recursive: true });
    fs.writeFileSync(path.join(root, dir, "database", "PG_VERSION"), tree);
    fs.writeFileSync(path.join(root, dir, "settings.json"), tree);
  }
  const tree = (dir) => ["database/PG_VERSION", "settings.json"].map((f) => {
    try { return fs.readFileSync(path.join(dir, f), "utf8"); } catch { return null; }
  });
  return { before, now, tree };
}

test("a tree in the old place is moved, and can go back", () => {
  const { before, now, tree } = folders({ before: "a" });
  assert.equal(moveTree(before, now), true);
  assert.deepEqual([tree(before), tree(now)], [[null, null], ["a", "a"]]);
  assert.equal(moveTree(before, now), false);
  moveTreeBack(before, now);
  assert.deepEqual([tree(before), tree(now)], [["a", "a"], [null, null]]);
});

test("a tree in the new place is never replaced", () => {
  const { before, now, tree } = folders({ before: "a", now: "b" });
  assert.equal(moveTree(before, now), false);
  assert.deepEqual([tree(before), tree(now)], [["a", "a"], ["b", "b"]]);
});

test("a move that was cut off is finished the next time", () => {
  const { before, now, tree } = folders({ before: "a" });
  fs.mkdirSync(now);
  fs.renameSync(path.join(before, "settings.json"), path.join(now, "settings.json"));
  assert.equal(moveTree(before, now), true);
  assert.deepEqual(tree(now), ["a", "a"]);
});
