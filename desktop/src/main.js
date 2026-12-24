// The desktop app: one window on the tree-app that src/backend.js starts and stops.
const { app, BrowserWindow, Menu, dialog, shell, session } = require("electron");
const fs = require("node:fs");
const path = require("node:path");
const { Backend, OldTreeError, WINDOW_COOKIE, payloadPaths } = require("./backend.js");
const { moveTree, moveTreeBack } = require("./data-folder.js");
const { isSignIn, openSignIn } = require("./sign-in.js");
const { Updates } = require("./updates.js");

// In the person's own folder, and not in AppData: Windows gives a Store app a private copy of
// AppData and deletes it with the app, and the tree must outlive both. Out here the Store version
// and the ordinary one open the same tree. Not in Documents, which OneDrive may sync: a database
// must not be synced while it is open.
const dataDir = process.env.COGNATE_DATA_DIR || path.join(app.getPath("home"), "cognate-data");
fs.mkdirSync(dataDir, { recursive: true });
app.setPath("userData", path.join(dataDir, "window"));
// Up to 0.8.0 the tree was in AppData.
const before = process.env.COGNATE_DATA_DIR ? null : path.join(process.env.LOCALAPPDATA ?? app.getPath("appData"), "cognate-data");
let moved = false;
let moveBack = false;

const escape = (s) => s.replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);
const splash = (text) => "data:text/html;charset=utf-8," + encodeURIComponent(`<!doctype html><title>cognate</title>
<style>:root{color-scheme:light dark}body{font:17px "Segoe UI",system-ui,sans-serif;display:grid;place-content:center;
height:90vh;text-align:center;background:light-dark(#F1F4F1,#131815);color:light-dark(#17201C,#E6ECE7)}
h1{font:600 40px Georgia,serif;color:light-dark(#2F5D50,#8FC1B0);margin:0}</style><h1>cognate</h1><p>${escape(text)}…</p>`);

let win = null;
let origin = null;
let closing = false;
let leaving = false;   // the person closed the window: whatever that interrupts isn't a failure

const backend = new Backend({
  paths: payloadPaths(path.join(process.resourcesPath, "payload")),
  dataDir,
  storeApp: process.windowsStore === true,
  nodeEnv: { ELECTRON_RUN_AS_NODE: "1" },
  onStep: (text) => { if (win && !origin) win.loadURL(splash(text)).catch(() => {}); },
  onExit: (name, log) => fail(new Error(`Part of cognate (${name}) stopped. Its log is ${log}`)),
});

function fail(e) {
  // It goes back once everything has stopped: the version that can open it looks there.
  if (e instanceof OldTreeError) moveBack = moved;
  if (closing || leaving) return;
  if (e instanceof OldTreeError) {
    dialog.showErrorBox("cognate can't open this family tree", `${e.message}\n\n${moved ? before : dataDir}`);
  } else {
    const where = before && fs.existsSync(path.join(before, "database")) ? before : dataDir;
    dialog.showErrorBox("cognate had to stop",
      `${e.message}\n\nYour family tree is still in ${where}. Opening cognate again may be all it needs.`);
  }
  app.quit();
}

/** Only the app's own pages open in the window; any other link goes to the person's browser. */
function keepInside(contents) {
  const outside = (url) => { if (/^https?:/.test(url)) shell.openExternal(url); };
  contents.setWindowOpenHandler(({ url }) => {
    if (origin && new URL(url).origin === origin) return { action: "allow" };
    outside(url);
    return { action: "deny" };
  });
  contents.on("did-create-window", (child) => keepInside(child.webContents));
  const stay = (event, url) => {
    if (origin && new URL(url).origin === origin) return;
    event.preventDefault();
    if (win && contents === win.webContents && isSignIn(url)) openSignIn(win, origin, url);
    else outside(url);
  };
  contents.on("will-navigate", stay);
  contents.on("will-redirect", stay);
}

/** A backup counts as saved once its file is where the person wanted it, not when they cancel.
 *  The page says so itself, as anything else it sends. */
function noteBackups() {
  session.defaultSession.on("will-download", (_, item) => {
    if (!origin || item.getURL() !== `${origin}/api/backup/file`) return;
    item.once("done", (_, state) => {
      if (state !== "completed") return;
      win?.webContents.executeJavaScript(`fetch("/api/backup/saved", { method: "POST" })
        .then(() => window.dispatchEvent(new Event("cognate-backup-saved")))`).catch(() => {});
    });
  });
}

function openWindow() {
  win = new BrowserWindow({
    width: 1280, height: 860, title: "cognate",
    webPreferences: { nodeIntegration: false, contextIsolation: true, sandbox: true },
  });
  keepInside(win.webContents);
  win.on("close", () => { leaving = true; });
  win.on("closed", () => { win = null; });
  win.loadURL(splash("Starting")).catch(() => {});
}

/** Null in the Store version, which the Store updates. COGNATE_UPDATE_URL is for the tests. */
function startUpdates() {
  if (process.windowsStore) return null;
  const file = path.join(dataDir, "logs", "updates.log");
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, "");
  return new Updates({
    updater: require("electron-updater").autoUpdater,
    url: process.env.COGNATE_UPDATE_URL,
    log: (text) => fs.appendFile(file, `${new Date().toISOString()} ${text}\n`, () => {}),
    onReady: askToUpdate,
  });
}
let updates = null;
let reopen = false;   // after installing the update

async function askToUpdate() {
  if (!win || closing || leaving) return;
  const { response } = await dialog.showMessageBox(win, {
    type: "info", title: "cognate", noLink: true,
    message: `cognate ${updates.ready} is ready to install`,
    detail: "Restarting takes about a minute, and anything typed but not saved is lost. "
      + "Otherwise it is installed when you close cognate.",
    // It can appear while someone is typing, so Enter and Esc must not restart.
    buttons: ["Restart now", "When I close cognate"], defaultId: 1, cancelId: 1,
  });
  if (response !== 0 || !win || closing || leaving) return;
  reopen = true;
  win.loadURL(splash("Closing, to install the new version")).catch(() => {});
  app.quit();
}

/** The menu's "Check for updates", which answers whatever comes of it. */
async function checkForUpdates() {
  if (updates.ready) return askToUpdate();
  const say = (message, detail) => win && dialog.showMessageBox(win, { type: "info", title: "cognate", message, detail });
  let version;
  try {
    version = await updates.look();
  } catch {
    return say("cognate couldn't check for a new version", "Check your internet connection and try again.");
  }
  if (!version) return say("You have the newest version", `cognate ${app.getVersion()}`);
  if (!updates.ready) return say(`cognate ${version} is being downloaded`, "You can go on working. cognate asks when it is ready to install.");
}

const menu = () => Menu.buildFromTemplate([
  { label: "File", submenu: [
    { label: "Open data folder", click: () => shell.openPath(dataDir) },
    { type: "separator" }, { role: "quit" }] },
  { role: "editMenu" },
  { label: "View", submenu: [
    { label: "Back", accelerator: "Alt+Left", click: () => win?.webContents.navigationHistory.goBack() },
    { label: "Forward", accelerator: "Alt+Right", click: () => win?.webContents.navigationHistory.goForward() },
    { role: "reload" }, { type: "separator" },
    { role: "resetZoom" }, { role: "zoomIn" }, { role: "zoomOut" }, { role: "togglefullscreen" }] },
  { label: "Help", submenu: [
    ...(updates ? [{ label: "Check for updates", click: checkForUpdates }, { type: "separator" }] : []),
    { label: `Version ${app.getVersion()}`, enabled: false }] },
]);

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => { if (win) { if (win.isMinimized()) win.restore(); win.focus(); } });
  
  app.on("window-all-closed", () => app.quit());
  let starting = null;
  app.on("before-quit", (event) => {
    event.preventDefault();
    if (closing) return;
    closing = true;
    // Let a start that is under way finish or fail first, so nothing it starts is left behind.
    Promise.resolve(starting).catch(() => {}).then(() => backend.stop())
      .then(() => { if (moveBack) moveTreeBack(before, dataDir); })
      // Last, and only if everything stopped: the installer replaces the programs that were running.
      .then(() => { if (updates?.ready) updates.install({ reopen }); })
      .catch((e) => console.error(e)).finally(() => app.exit(0));
  });
  app.whenReady().then(async () => {
    updates = startUpdates();
    Menu.setApplicationMenu(menu());
    session.defaultSession.setPermissionRequestHandler((_, permission, allow) =>
      allow(permission === "clipboard-sanitized-write"));
    noteBackups();
    openWindow();
    try {
      moved = before !== null && moveTree(before, dataDir);
    } catch (e) {
      throw new Error(`Your family tree couldn't be moved from ${before} (${e.code}). Restart the computer and try again.`);
    }
    starting = backend.start();
    const url = await starting;
    if (closing) return;
    origin = new URL(url).origin;
    // The app's pages are only shown to who has this (tree-app/proxy.ts). Not kept on disk.
    await session.defaultSession.cookies.set({ url: origin, name: WINDOW_COOKIE, value: backend.windowSecret,
      path: "/", httpOnly: true, sameSite: "strict" });
    await win?.loadURL(url);
    win?.webContents.navigationHistory.clear();   // Back must not lead to the "Starting" page
    // Offline, or GitHub can't be reached: the next start tries again.
    updates?.look().catch(() => {});
  }).catch(fail);
}
