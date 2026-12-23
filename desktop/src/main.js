// The desktop app: one window on the tree-app that src/backend.js starts and stops.
const { app, BrowserWindow, Menu, dialog, shell, session } = require("electron");
const fs = require("node:fs");
const path = require("node:path");
const { Backend, OldTreeError, WINDOW_COOKIE, payloadPaths } = require("./backend.js");
const { moveTree, moveTreeBack } = require("./data-folder.js");
const { isSignIn, openSignIn } = require("./sign-in.js");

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

const menu = Menu.buildFromTemplate([
  { label: "File", submenu: [
    { label: "Open data folder", click: () => shell.openPath(dataDir) },
    { type: "separator" }, { role: "quit" }] },
  { role: "editMenu" },
  { label: "View", submenu: [
    { label: "Back", accelerator: "Alt+Left", click: () => win?.webContents.navigationHistory.goBack() },
    { label: "Forward", accelerator: "Alt+Right", click: () => win?.webContents.navigationHistory.goForward() },
    { role: "reload" }, { type: "separator" },
    { role: "resetZoom" }, { role: "zoomIn" }, { role: "zoomOut" }, { role: "togglefullscreen" }] },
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
      .catch((e) => console.error(e)).finally(() => app.exit(0));
  });
  app.whenReady().then(async () => {
    Menu.setApplicationMenu(menu);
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
  }).catch(fail);
}
