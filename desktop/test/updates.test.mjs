import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { createRequire } from "node:module";
import { test } from "node:test";

const { Updates } = createRequire(import.meta.url)("../src/updates.js");

function setUp(check) {
  const updater = Object.assign(new EventEmitter(), {
    checks: 0, installs: [],
    checkForUpdates() { this.checks++; return check(); },
    install(...how) { this.installs.push(how); },
  });
  const ready = [];
  return { updater, ready, updates: new Updates({ updater, onReady: (v) => ready.push(v) }) };
}
const settled = () => new Promise((r) => setImmediate(r));

test("no new version", async () => {
  const { updates, ready } = setUp(async () => ({ isUpdateAvailable: false, updateInfo: { version: "1.0.0" } }));
  assert.equal(await updates.look(), null);
  assert.deepEqual([updates.ready, ready], [null, []]);
});

test("a new version is ready once it is downloaded, and asked about once", async () => {
  let finish;
  const downloadPromise = new Promise((r) => { finish = r; });
  const { updater, updates, ready } = setUp(async () => ({ isUpdateAvailable: true, updateInfo: { version: "1.1.0" }, downloadPromise }));
  assert.deepEqual(await Promise.all([updates.look(), updates.look()]), ["1.1.0", "1.1.0"]);
  assert.equal(updates.ready, null);
  finish();
  await settled();
  assert.deepEqual([updates.ready, ready], ["1.1.0", ["1.1.0"]]);
  const { checks } = updater;
  assert.equal(await updates.look(), "1.1.0");
  assert.equal(updater.checks, checks);
});

test("a download that fails is never installed, and can be tried again", async () => {
  const { updater, updates, ready } = setUp(async () => ({ isUpdateAvailable: true, updateInfo: { version: "1.1.0" },
    downloadPromise: Promise.reject(new Error("offline")) }));
  await updates.look();
  await settled();
  assert.deepEqual([updates.ready, updates.coming, ready], [null, null, []]);
  await updates.look();
  assert.equal(updater.checks, 2);
});

test("a check that fails says so to whoever asked", async () => {
  const { updater, updates } = setUp(async () => { throw new Error("offline"); });
  updater.emit("error", new Error("offline"));   // must not stop the app
  await assert.rejects(updates.look(), /offline/);
});

test("installs only when told to, and sends nothing that identifies the computer", () => {
  const { updater, updates } = setUp();
  assert.equal(updater.autoInstallOnAppQuit, false);
  assert.deepEqual(updater.requestHeaders, { "x-user-staging-id": "none" });
  updates.install({ reopen: true });
  updates.install({ reopen: false });
  assert.deepEqual(updater.installs, [[false, true], [true, false]]);
});
