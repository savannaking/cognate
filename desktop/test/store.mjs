// Installs the Store package (signed here with a throwaway certificate) and the ordinary installer
// on one computer, and checks that both open the same tree and neither can take it away. Only for a
// throwaway Windows computer (the GitHub build).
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
const attempt = async (what, f) => { try { console.log(what, "->", await f()); } catch (e) { process.exitCode = 1; console.log(what, "FAILED", String(e.stderr || e.stack || e).slice(0, 1500)); } };
const activate = (args) => ps(`Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices;
[ComImport, Guid("2e941141-7f97-4756-ba1d-9decde894a3d"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAam { int ActivateApplication([MarshalAs(UnmanagedType.LPWStr)] string id, [MarshalAs(UnmanagedType.LPWStr)] string args, int opts, out uint pid); }
[ComImport, Guid("45BA127D-10A8-46EA-8AB7-56EA9078943C")] public class Aam {}
public static class Go { public static uint Run(string id, string args) { uint pid; int hr = ((IAam)new Aam()).ActivateApplication(id, args, 0, out pid); Marshal.ThrowExceptionForHR(hr); return pid; } }
'@
[Go]::Run("${family}!cognate", "${args}")`);
let family;
const procs = () => ps(`(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -match 'cognate' } | ForEach-Object { $_.Name + ' ' + $_.ExecutablePath }) -join [Environment]::NewLine`);
const places = () => ({ home: path.join(process.env.USERPROFILE, "cognate-data"), plain: path.join(local, "cognate-data"), private: path.join(local, "Packages", family, "LocalCache", "Local", "cognate-data") });
const show = () => { for (const [k, d] of Object.entries(places())) console.log(k, d, fs.existsSync(d) ? fs.readdirSync(d).join(" ") + " | db: " + (fs.existsSync(path.join(d, "database")) ? fs.readdirSync(path.join(d, "database")).join(" ") : "-") : "absent"); };
async function windowOf(port) {
  for (let i = 0; i < 200; i++) {
    try {
      const b = await chromium.connectOverCDP(`http://127.0.0.1:${port}`, { timeout: 5000 });
      const p = b.contexts()[0].pages().find((x) => /^http:\/\/127/.test(x.url()));
      if (p) return [b, p];
      await b.close();
    } catch { /* not yet */ }
    await sleep(500);
  }
  for (const d of Object.values(places())) { const l = path.join(d, "logs"); if (fs.existsSync(l)) for (const f of fs.readdirSync(l)) console.log("--", f, fs.readFileSync(path.join(l, f), "utf8").slice(-1500)); }
  throw new Error("no window. " + ps("(Get-Process | ? MainWindowTitle | % { $_.Name + ': ' + $_.MainWindowTitle }) -join '; '"));
}
const close = async () => { try { execFileSync("taskkill", ["/IM", "cognate.exe"]); } catch { /* */ } for (let i = 0; i < 60 && procs(); i++) await sleep(1000); console.log("left:", procs() || "nothing"); };
const addMe = async (p, name) => {
  await p.getByRole("link", { name: "Add yourself" }).click();
  await p.getByLabel("Given names").fill("Zoë"); await p.getByLabel("Surname at birth").fill(name);
  await p.getByRole("button", { name: "Add me" }).click(); await p.waitForURL(new RegExp(`person/${name}-0001`), { timeout: 30000 });
  return p.url();
};

step("sign and install the package");
console.log(ps(`$c = New-SelfSignedCertificate -Type Custom -Subject 'CN=cognate-test' -KeyUsage DigitalSignature -CertStoreLocation Cert:\\CurrentUser\\My -TextExtension @('2.5.29.37={text}1.3.6.1.5.5.7.3.3','2.5.29.19={text}');
Export-Certificate -Cert $c -FilePath test.cer | Out-Null; Import-Certificate -FilePath test.cer -CertStoreLocation Cert:\\LocalMachine\\TrustedPeople | Out-Null;
$t = (Get-ChildItem 'C:\\Program Files (x86)\\Windows Kits\\10\\bin\\*\\x64\\signtool.exe' | Sort-Object FullName | Select-Object -Last 1).FullName; & $t sign /fd SHA256 /sha1 $c.Thumbprint '${appx}'; if ($LASTEXITCODE) { throw 'signtool' }
Add-AppxPackage '${appx}'; [Environment]::OSVersion.Version.ToString()`));
family = ps("(Get-AppxPackage cognate.placeholder).PackageFamilyName");
console.log(family);

const { home, plain: old, private: hidden } = places();
const person = async (p) => (await p.request.get(new URL("/person/Tester-0001", p.url()).href)).status();
const exe = path.join(local, "Programs", "cognate", "cognate.exe");
const openStore = async () => { activate("--remote-debugging-port=9333"); return windowOf(9333); };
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

if (process.env.EXPLORE) {
  const loc = ps("(Get-AppxPackage cognate.placeholder).InstallLocation");
  const ways = {
    command: () => ps(`Invoke-CommandInDesktopPackage -PackageFamilyName '${family}' -AppId cognate -Command '${loc}\\app\\cognate.exe' -Args '--remote-debugging-port=9333'`),
    explorer: () => ps(`Start-Process explorer.exe 'shell:AppsFolder\\${family}!cognate'`),
    activate: () => activate("--remote-debugging-port=9333"),
  };
  for (const [name, go] of Object.entries(ways)) {
    step(name);
    await attempt("start", () => { console.log(new Date().toISOString()); return go(); });
    await sleep(45_000);
    console.log(new Date().toISOString(), procs());
    console.log(ps("(Get-Process | ? MainWindowTitle | % { $_.Name + ': ' + $_.MainWindowTitle }) -join '; '"));
    show();
    for (const d of Object.values(places())) { const l = path.join(d, "logs"); if (fs.existsSync(l)) for (const f of fs.readdirSync(l)) console.log("--", f, fs.readFileSync(path.join(l, f), "utf8").slice(-800)); }
    try { console.log((await (await fetch("http://127.0.0.1:9333/json/list", { signal: AbortSignal.timeout(5000) })).text()).slice(0, 800)); } catch (e) { console.log("cdp:", String(e.cause ?? e)); }
    await attempt("close", close);
  }
  console.log(ps("(Get-WinEvent -LogName 'Microsoft-Windows-AppModel-Runtime/Admin','Microsoft-Windows-TWinUI/Operational' -MaxEvents 15 -ErrorAction SilentlyContinue | % { $_.Message }) -join [Environment]::NewLine"));
  process.exit(0);
}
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
step("certification kit");
await attempt("appcert", async () => { const k = "C:\\Program Files (x86)\\Windows Kits\\10\\App Certification Kit\\appcert.exe"; if (!fs.existsSync(k)) return "not here"; try { execFileSync(k, ["test", "-appxpackagepath", appx, "-reportoutputpath", path.join(shots, "wack.xml")], { encoding: "utf8", timeout: 900000 }); } catch (e) { console.log(String(e.stdout).slice(-1500)); }
  const x = fs.readFileSync(path.join(shots, "wack.xml"), "utf8"); return x.match(/OVERALL_RESULT="[^"]*"/)?.[0] + "\n" + [...x.matchAll(/<TEST [^>]*NAME="([^"]*)"[\s\S]*?<RESULT><!\[CDATA\[(\w+)/g)].map((m) => m[2] + " " + m[1]).join("\n") + "\n" + [...x.matchAll(/<MESSAGE TEXT="([^"]*)"/g)].slice(0, 60).map((m) => m[1]).join("\n"); });
