// Runs the backend without Electron, against a payload folder or programs named by COGNATE_TEST_*:
//   COGNATE_TEST_PG_BIN, COGNATE_TEST_PYTHON, COGNATE_TEST_APP (tree-app's standalone server.js)
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import test from "node:test";

const { Backend, WINDOW_COOKIE } = createRequire(import.meta.url)("../src/backend.js");
const root = path.resolve(import.meta.dirname, "../..");
const e = process.env;
e.DNA_API_WIKITREE_URL = "";     // nothing here may call the real WikiTree
const paths = {
  pgBin: e.COGNATE_TEST_PG_BIN, python: e.COGNATE_TEST_PYTHON, app: e.COGNATE_TEST_APP,
  pythonPath: path.join(root, "dna-api"), migrate: path.join(root, "desktop/backend/migrate.py"),
  serve: path.join(root, "desktop/backend/serve.py"), changes: path.join(root, "db/changes"),
  pgMajor: e.COGNATE_TEST_PG_MAJOR ?? "17",
};
const skip = !paths.pgBin && "COGNATE_TEST_PG_BIN is not set";
const alive = (pid) => { try { process.kill(pid, 0); return true; } catch { return false; } };
// Linux can list a process for a moment after it has ended.
async function leftOver(pids) {
  for (let i = 0; i < 30 && pids.some(alive); i++) await new Promise((r) => setTimeout(r, 100));
  return pids.filter(alive);
}

test("starts, stops, and starts again on the same tree", { skip }, async () => {
  const dataDir = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "cognate-")), "Zoë Test");
  fs.mkdirSync(dataDir);
  const postmaster = () => Number(fs.readFileSync(path.join(dataDir, "database/postmaster.pid"), "utf8").split("\n")[0]);

  const first = new Backend({ paths, dataDir });
  const url = await first.start();
  const cookie = `${WINDOW_COOKIE}=${first.windowSecret}`;
  for (const page of ["", "dna", "person/new", "relationships", "wikitree"]) {
    assert.equal((await fetch(url + page, { headers: { cookie } })).status, 200, page);
    assert.equal((await fetch(url + page)).status, 403, page);
  }
  const pids = [postmaster(), ...first.children.map((c) => c.pid)];
  await first.stop();
  assert.deepEqual(await leftOver(pids), [], "nothing is left running");

  // As after a crash: the database is still running when the next start comes.
  const crashed = new Backend({ paths, dataDir });
  await crashed.start();
  const orphan = postmaster();
  crashed.children.forEach((c) => c.kill("SIGKILL"));
  const next = new Backend({ paths, dataDir });
  assert.equal(await next.start(), url, "keeps its address");
  assert.deepEqual(await leftOver([orphan]), []);
  assert.equal(fs.readFileSync(next.log("migrate"), "utf8"), "", "nothing left to apply");
  await next.stop();
});
