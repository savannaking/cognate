// Installs, uses, updates and removes the built installers the way a person would. It installs
// cognate for the current user, so it is meant for a throwaway Windows computer (the GitHub build).
//   node test/windows.mjs <cognate-setup.exe> <a newer cognate-setup.exe>
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { _electron } from "playwright-core";
import { fakeWikiTree, signInAndFetch } from "./fake-wikitree.mjs";

if (!process.env.CI) throw new Error("This installs and removes cognate; it only runs in CI.");
const [setup, newer] = process.argv.slice(2).map((f) => path.resolve(f));
const shots = path.resolve("test-output");
fs.mkdirSync(shots, { recursive: true });
// People's folders have spaces and accents in them.
const dataDir = path.join(os.tmpdir(), "Zoë Test", "cognate-data");
// Nothing here may call the real WikiTree.
const wikitree = await fakeWikiTree();
// Stands in for the Releases page. It has nothing on it until `released` is true.
let released = false;
const asked = [];
const releases = http.createServer((req, res) => {
  asked.push(req);
  const file = path.join(path.dirname(newer), path.basename(new URL(req.url, "http://x").pathname));
  if (!released || !fs.existsSync(file)) return res.writeHead(404).end();
  res.writeHead(200, { "content-length": fs.statSync(file).size });
  fs.createReadStream(file).pipe(res);
});
await new Promise((r) => releases.listen(0, "127.0.0.1", r));
const env = { ...process.env, COGNATE_DATA_DIR: dataDir, DNA_API_WIKITREE_URL: wikitree.url,
  COGNATE_UPDATE_URL: `http://127.0.0.1:${releases.address().port}` };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const step = (s) => console.log(`\n== ${s}`);

const ps = (script) => execFileSync("powershell", ["-NoProfile", "-Command", script], { encoding: "utf8" }).trim();
const list = (json) => (json ? [JSON.parse(json)].flat() : []);
const installed = () => list(ps(`Get-ItemProperty HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\* |
  Where-Object DisplayName -like 'cognate*' | Select-Object DisplayName, DisplayVersion, UninstallString, QuietUninstallString | ConvertTo-Json`));
let dir;
let app;
const running = () => list(ps(`Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like '${dir}\\*' } |
  Select-Object ProcessId, Name | ConvertTo-Json`));

async function until(what, check, ms = 120_000) {
  const end = Date.now() + ms;
  while (Date.now() < end) { const v = await check(); if (v) return v; await sleep(500); }
  throw new Error(`Timed out waiting for ${what}`);
}
const allGone = () => until("every program to stop", () => running().length === 0, 60_000);
const address = () => until("cognate to open", () => {
  try { return JSON.parse(fs.readFileSync(path.join(dataDir, "running.json"), "utf8")).url; } catch { return null; }
});
const launch = () => spawn(path.join(dir, "cognate.exe"), { env, detached: true, stdio: "ignore" }).unref();
const hasTester = async (url) => {
  const { cookie } = JSON.parse(fs.readFileSync(path.join(dataDir, "running.json"), "utf8"));
  assert.equal((await fetch(url + "person/Sample-1")).status, 403, "only the app's window gets its pages");
  return (await fetch(url + "person/Sample-1", { headers: { cookie } })).ok;
};

try {
  step("install");
  execFileSync(setup, ["/S"]);
  dir = await until("the install", () => {
    const found = [path.join(process.env.LOCALAPPDATA, "Programs", "cognate")].find((d) => fs.existsSync(path.join(d, "cognate.exe")));
    return installed().length && found;
  });
  console.log(dir, installed()[0].DisplayVersion);
  for (const p of running()) try { process.kill(p.ProcessId); } catch { /* already gone */ }
  await allGone();

  step("first start, and add a person");
  let began = Date.now();
  app = await _electron.launch({ executablePath: path.join(dir, "cognate.exe"), env, timeout: 60_000 });
  const page = await app.firstWindow();
  await page.waitForURL(/^http:\/\/127\.0\.0\.1/, { timeout: 180_000 });
  console.log(`open after ${((Date.now() - began) / 1000).toFixed(1)} s`);
  await page.screenshot({ path: path.join(shots, "1-first-start.png") });
  await page.getByRole("link", { name: "Add yourself" }).click();
  await page.getByLabel("Given names").fill("Zoë");
  await page.getByLabel("Surname at birth").fill("Tester");
  await page.getByRole("button", { name: "Add me" }).click();
  await page.waitForURL(/person\/Tester-0001/, { timeout: 30_000 });
  await page.screenshot({ path: path.join(shots, "2-added-person.png"), fullPage: true });
  assert.equal((await page.request.get(new URL("/wikitree", page.url()).href)).status(), 200);
  await page.getByRole("button", { name: "Back" }).click();
  await page.getByRole("heading", { name: "Search" }).waitFor();
  assert.ok(await page.getByRole("button", { name: "Back" }).isDisabled(), "nothing before the first page");
  step("save a backup, change the tree, and restore it");
  const saved = path.join(os.tmpdir(), "Zoë Test", "backup.zip");
  // As the person would in Windows' own Save As window, which a test can't use.
  await app.evaluate(({ session }, to) => session.defaultSession.on("will-download", (_, item) => item.setSavePath(to)), saved);
  await page.getByRole("link", { name: "Backup", exact: true }).click();
  // The start page has the same words and a link called the same: wait for the Backup page itself.
  await page.getByRole("heading", { name: "Backup", exact: true }).waitFor();
  await page.getByText("You haven\u2019t saved a backup yet.").waitFor();
  await page.getByRole("link", { name: "Save a backup" }).click();
  await page.getByText(/^Last saved /).waitFor({ timeout: 30_000 });
  assert.ok(fs.statSync(saved).size > 1000);
  await page.screenshot({ path: path.join(shots, "4-backup.png"), fullPage: true });
  await page.goto(new URL("/person/new", page.url()).href);
  await page.getByLabel("Given names").fill("Later");
  await page.getByLabel("Surname at birth").fill("Sample");
  await page.locator("form button[type=submit]").last().click();
  await page.waitForURL(/person\/Sample-0001/, { timeout: 30_000 });
  await page.getByRole("link", { name: "Backup", exact: true }).click();
  await page.getByLabel(/Backup file/).setInputFiles(saved);
  const replace = page.getByRole("button", { name: /Replace my tree/ });
  await replace.waitFor({ timeout: 30_000 });
  assert.ok(await replace.isDisabled(), "not by accident");
  await page.getByLabel(/Type "replace"/).fill("replace");
  await replace.click();
  await page.getByText("Your backup has been restored.").waitFor({ timeout: 60_000 });
  assert.equal((await page.request.get(new URL("/person/Sample-0001", page.url()).href)).status(), 404);
  assert.equal((await page.request.get(new URL("/person/Tester-0001", page.url()).href)).status(), 200);
  step("sign in to WikiTree");
  await signInAndFetch(app, page, { already: "Tester-0001",
    shot: (name) => page.screenshot({ path: path.join(shots, `3-${name}.png`) }) });
  assert.equal((await page.request.get(new URL("/person/Tester-0001", page.url()).href)).status(), 404);
  await app.close();
  await allGone();

  step("a new version is downloaded, and installed when cognate is closed");
  released = true;
  const version = () => installed()[0]?.DisplayVersion;
  const updated = () => until("the update", () => /\.999$/.test(version() ?? "")
    && !ps("(Get-Process cognate-setup* -ErrorAction SilentlyContinue).Id") && fs.existsSync(path.join(dir, "cognate.exe")));
  /** Opens cognate and answers its question about the update with this button. */
  const answer = async (button) => {
    app = await _electron.launch({ executablePath: path.join(dir, "cognate.exe"), env, timeout: 60_000 });
    await app.evaluate(({ dialog }, wanted) => {
      dialog.showMessageBox = async (_, question) => {
        globalThis.question = question;
        return { response: question.buttons.indexOf(wanted) };
      };
    }, button);
    if (button === "Restart now") return;
    const question = await until("the question", () => app.evaluate(() => globalThis.question));
    console.log(question.message, question.buttons);
    assert.equal(question.message, "cognate 99.0.999 is ready to install");
    assert.equal(question.buttons[question.defaultId], "When I close cognate");
  };
  await answer("When I close cognate");
  assert.ok(!/\.999$/.test(version()), "not before it is closed");
  await app.close();
  await updated();
  await allGone();
  assert.equal(installed().length, 1);
  assert.ok(asked.length && asked.every((r) => r.headers["x-user-staging-id"] === "none"));
  launch();
  assert.ok(await hasTester(await address()));
  execFileSync("taskkill", ["/IM", "cognate.exe"]);
  await allGone();

  step("a new version is installed at once, and opens");
  const older = async () => {
    execFileSync(setup, ["/S"]);
    await until("the older version", () => !/\.999$/.test(version() ?? ".999"));
    for (const p of running()) try { process.kill(p.ProcessId); } catch { /* already gone */ }
    await allGone();
  };
  await older();
  await answer("Restart now");
  await updated();
  // Windows opens it afresh, without this test's settings, so on a tree in the usual place.
  const usual = path.join(os.homedir(), "cognate-data", "running.json");
  await until("the new version to open", () => [usual, path.join(dataDir, "running.json")].some((f) => fs.existsSync(f)));
  execFileSync("taskkill", ["/IM", "cognate.exe"]);
  await allGone();
  await older();
  released = false;

  step("start again: the person is still there");
  began = Date.now();
  launch();
  let url = await address();
  console.log(`open after ${((Date.now() - began) / 1000).toFixed(1)} s`);
  assert.ok(await hasTester(url));

  step("the app is killed, then started again");
  execFileSync("taskkill", ["/F", "/IM", "cognate.exe"]);
  console.log("left running:", running().map((p) => p.Name).join(", ") || "nothing");
  fs.rmSync(path.join(dataDir, "running.json"));
  launch();
  url = await address();
  assert.ok(await hasTester(url));

  step("update while it is open");
  execFileSync(newer, ["/S"]);
  await until("the update", () => installed()[0]?.DisplayVersion !== undefined && fs.existsSync(path.join(dir, "cognate.exe")));
  console.log("now", installed()[0].DisplayVersion, "- running:", running().map((p) => p.Name).join(", ") || "nothing");
  assert.equal(installed().length, 1);
  assert.match(installed()[0].DisplayVersion, /\.999$/);
  fs.rmSync(path.join(dataDir, "running.json"), { force: true });
  launch();
  url = await address();
  assert.ok(await hasTester(url));

  step("close the window the moment it opens");
  execFileSync("taskkill", ["/IM", "cognate.exe"]);   // without /F: asks, like the X button
  await allGone();
  assert.ok(!fs.existsSync(path.join(dataDir, "running.json")), "it closed down properly");

  step("uninstall: the family tree stays");
  const [, exe] = installed()[0].QuietUninstallString.match(/^"([^"]+)"/);
  execFileSync(exe, ["/S", "/currentuser"]);
  await until("the uninstall", () => installed().length === 0 && !fs.existsSync(path.join(dir, "cognate.exe")));
  assert.ok(fs.existsSync(path.join(dataDir, "database", "PG_VERSION")));
  console.log("\nAll passed.");
} catch (e) {
  console.error(e);
  if (dir) console.error("running:", running());
  console.error("windows:", ps("Get-Process | Where-Object MainWindowTitle | ForEach-Object { $_.Name + ': ' + $_.MainWindowTitle }"));
  process.exitCode = 1;
  // Left open, it would keep this program from ending.
  await Promise.race([app?.close().catch(() => {}), sleep(30_000)]);
} finally {
  releases.closeAllConnections();
  releases.close();
  // File by file: on Windows, Node 22's cpSync crashes on a path with an accent in it.
  const logs = path.join(dataDir, "logs");
  for (const f of fs.existsSync(logs) ? fs.readdirSync(logs) : []) fs.copyFileSync(path.join(logs, f), path.join(shots, f));
}
