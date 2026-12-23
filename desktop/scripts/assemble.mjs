// Collects everything the installed app starts into desktop/payload (Windows x64):
//   postgres/   the parts of Postgres that are used    python/    Python with dna-api's packages
//   dna-api/    dna-api                                 tree-app/  the built tree-app
//   backend/    migrate.py, serve.py                    changes/   db/changes
// Run it on Windows: `npm run assemble`, then `npm run dist`.
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";

if (process.platform !== "win32") throw new Error("The Windows app is put together on Windows.");

const desktop = path.resolve(import.meta.dirname, "..");
const root = path.resolve(desktop, "..");
const payload = path.join(desktop, "payload");
const cache = path.join(desktop, ".cache");

const DOWNLOADS = {
  // The Postgres project's Windows build, as repackaged by zonky.io and embedded-postgres.
  postgres: {
    url: "https://registry.npmjs.org/@embedded-postgres/windows-x64/-/windows-x64-17.12.0-beta.19.tgz",
    sha256: "7abb702ed3b9b82fe2807e48938f53638ee61f91f9f79454895c28b9205b956a",
  },
  // python.org's own build, in the form made for bundling.
  python: {
    url: "https://api.nuget.org/v3-flatcontainer/python/3.13.17/python.3.13.17.nupkg",
    sha256: "dce409744b088f94c6e37ba41f8100c384c27e029e843237364c602d30d475e5",
  },
};

const run = (exe, args, opts = {}) => execFileSync(exe, args, { stdio: "inherit", ...opts });
const copy = (from, to, opts = {}) => fs.cpSync(from, to, { recursive: true, dereference: true, ...opts });
const drop = (...parts) => fs.rmSync(path.join(...parts), { recursive: true, force: true });

async function unpacked(name) {
  const { url, sha256 } = DOWNLOADS[name];
  const file = path.join(cache, `${name}-${sha256.slice(0, 12)}.archive`);
  if (!fs.existsSync(file)) {
    const res = await fetch(url);
    if (!res.ok) throw new Error(`${url}: ${res.status}`);
    fs.writeFileSync(file, Buffer.from(await res.arrayBuffer()));
  }
  const got = createHash("sha256").update(fs.readFileSync(file)).digest("hex");
  if (got !== sha256) { fs.rmSync(file); throw new Error(`${url} has checksum ${got}, not ${sha256}`); }
  const to = path.join(cache, name);
  drop(to);
  fs.mkdirSync(to);
  // Windows' own tar reads both .tgz and .nupkg (a zip).
  run(path.join(process.env.SystemRoot, "System32", "tar.exe"), ["-xf", file, "-C", to]);
  return to;
}

/** Microsoft's C++ runtime, which Postgres needs and a new computer may not have. The files in
 *  Visual Studio's Redist folder are the ones it allows to be shipped beside a program. */
function cppRuntime() {
  const redist = fs.globSync("C:/Program Files*/Microsoft Visual Studio/*/*/VC/Redist/MSVC/*/x64/Microsoft.VC14*.CRT");
  const newest = redist.sort().at(-1);
  if (!newest) throw new Error("Visual Studio's C++ redistributable files aren't on this computer.");
  return newest;
}

drop(payload);
fs.mkdirSync(payload);
fs.mkdirSync(cache, { recursive: true });

console.log("== Postgres");
const pg = path.join(payload, "postgres");
copy(path.join(await unpacked("postgres"), "package", "native"), pg);
for (const f of fs.readdirSync(path.join(pg, "bin"))) if (/^(wx|testplug|libcurl)/.test(f)) drop(pg, "bin", f);
drop(pg, "pg-symlinks.json");
for (const f of ["vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll"]) {
  fs.copyFileSync(path.join(cppRuntime(), f), path.join(pg, "bin", f));
}

console.log("== Python and dna-api");
const python = path.join(payload, "python");
copy(path.join(await unpacked("python"), "tools"), python);
const exe = path.join(python, "python.exe");
run(exe, ["-m", "pip", "install", "--disable-pip-version-check", "--no-compile", "--only-binary=:all:", "--no-deps",
  "-r", path.join(desktop, "requirements.txt")]);
run(exe, ["-m", "pip", "check"]);
drop(python, "Lib", "site-packages", "pip");
for (const d of ["include", "libs", "Lib/test", "Lib/idlelib", "Lib/tkinter", "Lib/ensurepip", "Scripts"]) drop(python, d);
for (const d of fs.globSync("**/__pycache__", { cwd: payload })) drop(payload, d);
copy(path.join(root, "dna-api", "dna_api"), path.join(payload, "dna-api", "dna_api"),
  { filter: (f) => !f.includes("__pycache__") });
fs.copyFileSync(path.join(root, "dna-api", "openapi.yaml"), path.join(payload, "dna-api", "openapi.yaml"));
copy(path.join(desktop, "backend"), path.join(payload, "backend"), { filter: (f) => !f.includes("__pycache__") });
copy(path.join(root, "db", "changes"), path.join(payload, "changes"));
// Fails here, and not on someone's computer, if a package is missing. -B: leave no __pycache__.
run(exe, ["-B", "-c", "import psycopg, uvicorn, dna_api.app"],
  { env: { ...process.env, PYTHONPATH: path.join(payload, "dna-api"), PYTHONNOUSERSITE: "1" } });

console.log("== tree-app");
const app = path.join(root, "tree-app");
const npm = (...args) => run("npm", args, { cwd: app, shell: true, env: { ...process.env, COGNATE_STANDALONE: "1" } });
npm("ci");
npm("run", "build");
copy(path.join(app, ".next", "standalone"), path.join(payload, "tree-app"));
// Next links to some packages from .next/node_modules, and cpSync leaves those as links to this
// computer's folders. A Store package can't hold links, so put the packages themselves there.
const linked = path.join(payload, "tree-app", ".next", "node_modules");
for (const f of fs.existsSync(linked) ? fs.readdirSync(linked) : []) {
  const link = path.join(linked, f);
  if (!fs.lstatSync(link).isSymbolicLink()) continue;
  const target = fs.realpathSync(link);
  fs.unlinkSync(link);
  copy(target, link);
}
copy(path.join(app, ".next", "static"), path.join(payload, "tree-app", ".next", "static"));
