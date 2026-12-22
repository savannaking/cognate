// EXPLORATORY: what Windows does with the Store package.
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright-core";

if (!process.env.CI) throw new Error("CI only");
const [appx, setup] = process.argv.slice(2).map((f) => path.resolve(f));
const local = process.env.LOCALAPPDATA;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const ps = (script) => execFileSync("powershell", ["-NoProfile", "-Command", "$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue';" + script], { encoding: "utf8" }).trim();
const step = (s) => console.log(`\n== ${s}`);
const shots = path.resolve("test-output"); fs.mkdirSync(shots, { recursive: true });
const attempt = async (what, f) => { try { console.log(what, "->", await f()); } catch (e) { console.log(what, "FAILED", String(e.stderr || e.stack || e).slice(0, 1500)); } };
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
const places = () => ({ plain: path.join(local, "cognate-data"), private: path.join(local, "Packages", family, "LocalCache", "Local", "cognate-data") });
const show = () => { for (const [k, d] of Object.entries(places())) console.log(k, d, fs.existsSync(d) ? fs.readdirSync(d).join(" ") + " | db: " + (fs.existsSync(path.join(d, "database")) ? fs.readdirSync(path.join(d, "database")).join(" ") : "-") : "absent"); };
async function windowOf(port) {
  for (let i = 0; i < 240; i++) {
    try {
      const b = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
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

await attempt("first start", async () => {
  const t = Date.now(); activate("--remote-debugging-port=9333"); const [b, p] = await windowOf(9333);
  console.log(`open after ${(Date.now() - t) / 1000}s`); const u = await addMe(p, "Tester"); await p.screenshot({ path: path.join(shots, "store.png") }); await b.close(); return u;
});
console.log(procs()); show(); await close(); show();
await attempt("second start", async () => { activate("--remote-debugging-port=9333"); const [b, p] = await windowOf(9333); const s = (await p.request.get(new URL("/person/Tester-0001", p.url()).href)).status(); await b.close(); return s; });
await close();
step("uninstall"); ps(`Get-AppxPackage cognate.placeholder | Remove-AppxPackage`); await sleep(3000); show();

step("the ordinary version first, then the Store version");
await attempt("ordinary", async () => {
  execFileSync(setup, ["/S"]); await sleep(8000); execFileSync("taskkill", ["/F", "/IM", "cognate.exe"], { stdio: "ignore" }); }) ;
await sleep(3000);
const exe = path.join(local, "Programs", "cognate", "cognate.exe");
const plain = () => ps(`Start-Process '${exe}' -ArgumentList '--remote-debugging-port=9334'`);
await attempt("ordinary opens", async () => { plain(); const [b, p] = await windowOf(9334); const u = await addMe(p, "Plain"); await b.close(); return u; });
await close(); show();
ps(`Add-AppxPackage '${appx}'`);
await attempt("Store version over it", async () => { activate("--remote-debugging-port=9333"); const [b, p] = await windowOf(9333); const s = (await p.request.get(new URL("/person/Plain-0001", p.url()).href)).status(); await b.close(); return s; });
show();
await attempt("both at once", async () => { plain(); const [b, p] = await windowOf(9334); await b.close(); return "a second one opened " + p.url(); });
await close(); show();
await attempt("ordinary again", async () => { plain(); const [b, p] = await windowOf(9334); const s = (await p.request.get(new URL("/person/Plain-0001", p.url()).href)).status(); await b.close(); return s; });
await close(); show();
step("certification kit");
await attempt("appcert", async () => { const k = "C:\\Program Files (x86)\\Windows Kits\\10\\App Certification Kit\\appcert.exe"; if (!fs.existsSync(k)) return "not here"; try { execFileSync(k, ["test", "-appxpackagepath", appx, "-reportoutputpath", path.join(shots, "wack.xml")], { encoding: "utf8", timeout: 900000 }); } catch (e) { console.log(String(e.stdout).slice(-1500)); }
  const x = fs.readFileSync(path.join(shots, "wack.xml"), "utf8"); return x.match(/OVERALL_RESULT="[^"]*"/)?.[0] + "\n" + [...x.matchAll(/<TEST [^>]*NAME="([^"]*)"[\s\S]*?<RESULT><!\[CDATA\[(\w+)/g)].map((m) => m[2] + " " + m[1]).join("\n") + "\n" + [...x.matchAll(/<MESSAGE TEXT="([^"]*)"/g)].slice(0, 60).map((m) => m[1]).join("\n"); });
