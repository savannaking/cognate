// Installs the Store package and the ordinary installer on one computer, and checks that both open
// the same tree and neither can take it away. Only for a throwaway Windows computer: see
// .github/workflows/store.yml, which signs the package with a certificate made up there and runs this
// as someone who isn't an administrator, as most people are.
//   node test/store.mjs <cognate-store.appx> <cognate-setup.exe>
import { execFileSync } from "node:child_process";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright-core";

if (!process.env.CI) throw new Error("This installs and removes cognate; it only runs in CI.");
const [appx, setup] = process.argv.slice(2).map((f) => path.resolve(f));
const local = process.env.LOCALAPPDATA;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const ps = (script) => execFileSync("powershell", ["-NoProfile", "-Command", "$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue';" + script], { encoding: "utf8", timeout: 90_000 }).trim();
const step = (s) => console.log(`\n== ${s}`);
const shots = path.resolve("test-output"); fs.mkdirSync(shots, { recursive: true });
const attempt = async (what, f) => { try { console.log(what, "->", await f()); } catch (e) { console.log(what, "FAILED", String(e.stderr || e.stack || e).slice(0, 1500)); await close(); process.exit(1); } };
let family;
const procs = () => ps(`(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -match 'cognate' } | ForEach-Object { $_.Name + ' ' + $_.ExecutablePath }) -join [Environment]::NewLine`);
const places = () => ({ home: path.join(process.env.USERPROFILE, "cognate-data"), plain: path.join(local, "cognate-data"), private: path.join(local, "Packages", family, "LocalCache", "Local", "cognate-data") });
const show = () => { for (const [k, d] of Object.entries(places())) console.log(k, d, fs.existsSync(d) ? fs.readdirSync(d).join(" ") + " | db: " + (fs.existsSync(path.join(d, "database")) ? fs.readdirSync(path.join(d, "database")).join(" ") : "-") : "absent"); };
async function windowOf(port) {
  const until = Date.now() + 100_000;
  let why;
  while (Date.now() < until) {
    try {
      const b = await chromium.connectOverCDP(`http://127.0.0.1:${port}`, { timeout: 10_000 });
      const p = b.contexts()[0].pages().find((x) => /^http:\/\/127/.test(x.url()));
      if (p) return [b, p];
      why = "pages: " + b.contexts()[0].pages().map((x) => x.url().slice(0, 60));
      await b.close();
    } catch (e) { why = String(e).slice(0, 600); }
    await sleep(1000);
  }
  for (const d of Object.values(places())) {
    const l = path.join(d, "logs");
    for (const f of fs.existsSync(l) ? fs.readdirSync(l) : []) console.log("--", f, fs.readFileSync(path.join(l, f), "utf8").slice(-1500));
  }
  try { console.log((await (await fetch(`http://127.0.0.1:${port}/json/list`, { signal: AbortSignal.timeout(5000) })).text()).slice(0, 1500)); } catch (e) { console.log(String(e.cause ?? e)); }
  console.log(procs());
  throw new Error(`No window. ${why}\n` + ps("(Get-Process | ? MainWindowTitle | % { $_.Name + ': ' + $_.MainWindowTitle }) -join '; '"));
}
const close = async () => { try { execFileSync("taskkill", ["/IM", "cognate.exe"], { stdio: "ignore" }); } catch { /* */ } for (let i = 0; i < 60 && procs(); i++) await sleep(1000); console.log("left:", procs() || "nothing"); };
const addMe = async (p, name) => {
  await p.getByRole("link", { name: "Add yourself" }).click();
  await p.getByLabel("Given names").fill("Zoë"); await p.getByLabel("Surname at birth").fill(name);
  await p.getByRole("button", { name: "Add me" }).click(); await p.waitForURL(new RegExp(`person/${name}-0001`), { timeout: 30000 });
  return p.url();
};

step("install the package");
ps(`Add-AppxPackage '${appx}'`);
family = ps("(Get-AppxPackage cognate.placeholder).PackageFamilyName");
console.log(family);

const { home, plain: old, private: hidden } = places();
const person = async (p) => (await p.request.get(new URL("/person/Tester-0001", p.url()).href)).status();
const exe = path.join(local, "Programs", "cognate", "cognate.exe");
const openStore = async () => { ps(`$p = Get-AppxPackage cognate.placeholder; Invoke-CommandInDesktopPackage -PackageFamilyName $p.PackageFamilyName -AppId cognate -Command "$($p.InstallLocation)\\app\\cognate.exe" -Args '--remote-debugging-port=9333'`); return windowOf(9333); };
const openOrdinary = async () => { ps(`Start-Process '${exe}' -ArgumentList '--remote-debugging-port=9334'`); return windowOf(9334); };
/** Opens one of the two, checks the tree is there, and closes it. */
const sameTree = async (open) => {
  const [b, p] = await open();
  const status = await person(p);
  await b.close(); await close();
  assert.equal(status, 200); assert.ok(fs.existsSync(path.join(home, "database", "PG_VERSION")));
  assert.ok(!fs.existsSync(path.join(old, "database"))); assert.ok(!fs.existsSync(path.join(hidden, "database")));
  return "the tree is there";
};

await attempt("the Store version starts, and a person is added", async () => {
  const t = Date.now(); const [b, p] = await openStore();
  console.log(`open after ${(Date.now() - t) / 1000} s`);
  await addMe(p, "Tester"); await p.screenshot({ path: path.join(shots, "store.png") });
  console.log(procs()); await b.close(); await close(); show();
});
await attempt("it starts again", () => sameTree(openStore));
await attempt("it is uninstalled: the tree stays", async () => {
  ps("Get-AppxPackage cognate.placeholder | Remove-AppxPackage"); await sleep(3000);
  assert.ok(fs.existsSync(path.join(home, "database", "PG_VERSION")));
});
await attempt("the ordinary version is installed", async () => {
  execFileSync(setup, ["/S"]); await sleep(8000);
  try { execFileSync("taskkill", ["/F", "/IM", "cognate.exe"], { stdio: "ignore" }); } catch { /* it didn't start by itself */ }
  await sleep(3000); return fs.existsSync(exe);
});
await attempt("the ordinary version opens it", () => sameTree(openOrdinary));
await attempt("the Store version is installed again", () => ps(`Add-AppxPackage '${appx}'`));
await attempt("the Store version opens it", () => sameTree(openStore));
await attempt("both at once: the second one gives way", async () => {
  const [b, p] = await openStore();
  ps(`Start-Process '${exe}'`); await sleep(10_000);
  assert.ok(!procs().includes("Programs"), procs());
  assert.equal(await person(p), 200); await b.close(); await close();
});
const goBack = () => { fs.rmSync(old, { recursive: true, force: true }); fs.renameSync(home, old); };
await attempt("a tree in AppData is moved by the ordinary version", () => { goBack(); return sameTree(openOrdinary); });
await attempt("a tree in AppData is moved by the Store version", () => { goBack(); return sameTree(openStore); });
await attempt("and the ordinary version opens that", () => sameTree(openOrdinary));
show();
