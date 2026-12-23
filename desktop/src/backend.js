// Starts and stops what the app runs on: Postgres, dna-api and tree-app, all on 127.0.0.1.
// Nothing here uses Electron, so test/backend.test.mjs can run it on its own.
//
//   <data>/database/       the family tree (a Postgres data folder)
//   <data>/settings.json   the database's password (made up on the first start) and the app's port
//   <data>/logs/           one log per program, from the latest start
//   <data>/running.json    while the app is open: its address, and the cookie its pages ask for
const { spawn } = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");

const PG_MAJOR = "17";
const WINDOW_COOKIE = "cognate_window";
const EXE = process.platform === "win32" ? ".exe" : "";

class StartError extends Error {}
/** The tree is from before 0.6.0. Its message says all there is to say, and trying again won't help. */
class OldTreeError extends StartError {}

/** Where things are in the installed app's payload folder (see scripts/assemble.mjs). */
function payloadPaths(payload) {
  return {
    pgBin: path.join(payload, "postgres", "bin"),
    python: path.join(payload, "python", "python" + EXE),
    pythonPath: path.join(payload, "dna-api"),
    migrate: path.join(payload, "backend", "migrate.py"),
    serve: path.join(payload, "backend", "serve.py"),
    changes: path.join(payload, "changes"),
    app: path.join(payload, "tree-app", "server.js"),
    pgMajor: PG_MAJOR,
  };
}

function freePort(preferred) {
  const attempt = (port) => new Promise((resolve, reject) => {
    const s = net.createServer();
    s.once("error", reject);
    s.listen(port, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); });
  });
  return attempt(preferred || 0).catch(() => attempt(0));
}

class Backend {
  /** node: the program (and its environment) that runs tree-app's server.
   *  storeApp: installed from the Microsoft Store. initdb and pg_ctl start Postgres with fewer rights
   *  than they have themselves, and Windows doesn't let a program with such reduced rights start others
   *  from a Store package ("Access is denied"). So there Postgres is started without that step, which
   *  it accepts from anyone who isn't running as administrator. */
  constructor({ paths, dataDir, storeApp = false, node = process.execPath, nodeEnv = {}, onExit = () => {}, onStep = () => {} }) {
    Object.assign(this, { paths, dataDir, storeApp, node, nodeEnv, onExit, onStep });
    this.db = path.join(dataDir, "database");
    this.logs = path.join(dataDir, "logs");
    this.children = [];
    this.stopping = false;
  }

  log(name) { return path.join(this.logs, name + ".log"); }

  settings() {
    const file = path.join(this.dataDir, "settings.json");
    if (fs.existsSync(file)) return JSON.parse(fs.readFileSync(file, "utf8"));
    if (fs.existsSync(this.db)) throw new StartError(`${file} is missing. It has the password of the database beside it.`);
    const made = { databasePassword: crypto.randomBytes(24).toString("hex") };
    this.saveSettings(made);
    return made;
  }

  saveSettings(s) {
    const file = path.join(this.dataDir, "settings.json");
    fs.writeFileSync(file + ".new", JSON.stringify(s, null, 2), { mode: 0o600 });
    fs.renameSync(file + ".new", file);
  }

  /** Runs a program to its end. Its output goes to a file and not a pipe, because Postgres
   *  inherits pg_ctl's output and would hold a pipe open for as long as it runs. */
  async run(name, exe, args, { env = {}, ok = [0] } = {}) {
    const out = fs.openSync(this.log(name), "w");
    try {
      const code = await new Promise((resolve, reject) => {
        const p = spawn(exe, args, { stdio: ["ignore", out, out], windowsHide: true, env: { ...process.env, ...env } });
        p.once("error", reject);
        p.once("exit", (c) => resolve(c ?? -1));
      });
      if (!ok.includes(code)) {
        throw new StartError(`${name} failed (${code}).\n\n${fs.readFileSync(this.log(name), "utf8").trim().slice(-2000)}`);
      }
      return code;
    } finally {
      fs.closeSync(out);
    }
  }

  pgCtl(name, args, opts) {
    return this.run(name, path.join(this.paths.pgBin, "pg_ctl" + EXE), args, opts);
  }

  async startDatabase(password) {
    if (!fs.existsSync(path.join(this.db, "PG_VERSION"))) {
      this.onStep("Creating your family tree's database");
      // Made beside its final place and renamed, so an interrupted first start leaves nothing
      // that looks like a database.
      const fresh = this.db + ".new";
      const pw = path.join(this.dataDir, "initdb-password");
      fs.rmSync(fresh, { recursive: true, force: true });
      fs.writeFileSync(pw, password, { mode: 0o600 });
      try {
        await this.run("initdb", path.join(this.paths.pgBin, "initdb" + EXE), [
          "-D", fresh, "-U", "tree", "--pwfile", pw, "--auth=scram-sha-256", "--encoding=UTF8",
          // Names sort the same on every computer, whatever its language.
          "--locale=C", "--locale-provider=icu", "--icu-locale=und",
        ], this.storeApp ? { env: { PG_RESTRICT_EXEC: "1" } } : {});     // says that step has been done
      } finally {
        fs.rmSync(pw, { force: true });
      }
      fs.renameSync(fresh, this.db);
    }
    const major = fs.readFileSync(path.join(this.db, "PG_VERSION"), "utf8").trim();
    if (major !== this.paths.pgMajor) {
      throw new StartError(`This family tree is in a Postgres ${major} database and this version of cognate has Postgres ${this.paths.pgMajor}.`);
    }

    // Still running after a crash: stop it properly first. (3 means it isn't running.)
    if (await this.pgCtl("postgres-status", ["status", "-D", this.db], { ok: [0, 3] }) === 0) await this.stopDatabase();

    this.onStep("Opening your family tree");
    const port = await freePort();
    fs.rmSync(this.log("postgres"), { force: true });
    const options = ["-p", String(port), "-c", "listen_addresses=127.0.0.1", "-c", "unix_socket_directories="];
    if (this.storeApp) await this.startPostgres(options);
    else {
      await this.pgCtl("postgres-start", ["start", "-w", "-t", "120", "-D", this.db, "-l", this.log("postgres"),
        "-o", options.join(" ")]);
    }
    this.databaseRunning = true;
    return `postgresql://tree:${password}@127.0.0.1:${port}/`;
  }

  /** What `pg_ctl start -w` does, without taking rights away first. */
  async startPostgres(options) {
    const out = fs.openSync(this.log("postgres"), "w");
    const child = spawn(path.join(this.paths.pgBin, "postgres" + EXE), ["-D", this.db, ...options],
      { stdio: ["ignore", out, out], windowsHide: true });
    fs.closeSync(out);
    let gone = null;
    child.once("error", (e) => { gone = e.message; });
    child.once("exit", (code) => { gone ??= `stopped (${code})`; });
    const until = Date.now() + 120_000;
    // Postgres writes its state on line 8 of this file, and its process ID on line 1.
    const ready = () => {
      try {
        const lines = fs.readFileSync(path.join(this.db, "postmaster.pid"), "utf8").split("\n");
        return Number(lines[0]) === child.pid && lines[7]?.trim() === "ready";
      } catch { return false; }
    };
    while (!ready()) {
      const log = () => fs.readFileSync(this.log("postgres"), "utf8").trim().slice(-2000);
      if (gone && /administrative permissions/.test(log())) {
        throw new StartError("cognate from the Microsoft Store can't run as administrator. Open it the normal way.");
      }
      if (gone) throw new StartError(`postgres ${gone}.\n\n${log()}`);
      if (Date.now() > until) { child.kill(); throw new StartError(`postgres didn't start. Its log is ${this.log("postgres")}`); }
      await new Promise((r) => setTimeout(r, 100));
    }
  }

  async stopDatabase() {
    await this.pgCtl("postgres-stop", ["stop", "-w", "-t", "60", "-m", "fast", "-D", this.db]);
    this.databaseRunning = false;
  }

  /** Starts a program that keeps running, and waits until `url` answers. */
  async serve(name, exe, args, env, url, headers) {
    const out = fs.openSync(this.log(name), "w");
    const child = spawn(exe, args, { stdio: ["pipe", out, out], windowsHide: true, env: { ...process.env, ...env } });
    fs.closeSync(out);
    child.stdin.on("error", () => {});
    let gone = null;
    child.once("error", (e) => { gone = e.message; });
    child.once("exit", (code) => {
      gone ??= `stopped (${code})`;
      if (child.ready && !this.stopping) this.onExit(name, this.log(name));
    });
    this.children.push(child);
    const until = Date.now() + 90_000;
    for (;;) {
      if (gone) throw new StartError(`${name} ${gone}.\n\n${fs.readFileSync(this.log(name), "utf8").trim().slice(-2000)}`);
      try {
        const res = await fetch(url, { headers, signal: AbortSignal.timeout(10_000) });
        await res.arrayBuffer();
        if (res.ok) break;
      } catch { /* not up yet */ }
      if (Date.now() > until) throw new StartError(`${name} didn't answer. Its log is ${this.log(name)}`);
      await new Promise((r) => setTimeout(r, 150));
    }
    child.ready = true;
  }

  /** Starts everything and returns the app's address. `this.windowSecret` is then what its pages
   *  must be asked with, in the cookie WINDOW_COOKIE (tree-app/proxy.ts). */
  async start() {
    // Two secrets, new at each start, so that nothing else on the computer can use the app's
    // addresses: tree-app has the one for dna-api, and the app's window the one for tree-app.
    const apiSecret = crypto.randomBytes(24).toString("hex");
    this.windowSecret = crypto.randomBytes(24).toString("hex");
    const cookie = `${WINDOW_COOKIE}=${this.windowSecret}`;
    fs.mkdirSync(this.logs, { recursive: true });
    const settings = this.settings();
    const server = await this.startDatabase(settings.databasePassword);
    const python = {
      PYTHONPATH: this.paths.pythonPath, PYTHONUTF8: "1", PYTHONNOUSERSITE: "1", PYTHONDONTWRITEBYTECODE: "1",
      DNA_API_DATABASE_URL: server + "tree", DNA_API_CHANGES_DIR: this.paths.changes,
    };
    this.onStep("Getting everything ready");
    const migrated = await this.run("migrate", this.paths.python, [this.paths.migrate, this.paths.changes],
      { env: { ...python, COGNATE_CREATE_FROM: server + "postgres" }, ok: [0, 3] });
    if (migrated === 3) throw new OldTreeError(fs.readFileSync(this.log("migrate"), "utf8").trim());

    const apiPort = await freePort();
    const api = `http://127.0.0.1:${apiPort}`;
    await this.serve("dna-api", this.paths.python, [this.paths.serve, String(apiPort)],
      { ...python, DNA_API_SECRET: apiSecret }, `${api}/openapi.json`, { "x-cognate-secret": apiSecret });

    const appPort = await freePort(settings.appPort);
    if (appPort !== settings.appPort) this.saveSettings({ ...settings, appPort });
    const url = `http://127.0.0.1:${appPort}/`;
    await this.serve("tree-app", this.node, [path.join(__dirname, "serve-app.js"), this.paths.app], {
      ...this.nodeEnv, NODE_ENV: "production", HOSTNAME: "127.0.0.1", PORT: String(appPort),
      DNA_API_SECRET: apiSecret, COGNATE_WINDOW_SECRET: this.windowSecret,
      DNA_API_URL: api, DATABASE_URL: server + "tree", COGNATE_DESKTOP: "1", NEXT_TELEMETRY_DISABLED: "1",
    }, url, { cookie });
    fs.writeFileSync(path.join(this.dataDir, "running.json"), JSON.stringify({ url, cookie }), { mode: 0o600 });
    return url;
  }

  async stop() {
    this.stopping = true;
    fs.rmSync(path.join(this.dataDir, "running.json"), { force: true });
    await Promise.all(this.children.map((c) => new Promise((resolve) => {
      if (c.exitCode !== null || c.signalCode !== null || !c.pid) return resolve();
      const force = setTimeout(() => c.kill("SIGKILL"), 5000);
      c.once("exit", () => { clearTimeout(force); resolve(); });
      c.stdin.end();
    })));
    if (this.databaseRunning) await this.stopDatabase();
  }
}

module.exports = { Backend, StartError, OldTreeError, WINDOW_COOKIE, payloadPaths };
