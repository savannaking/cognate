// Signing in to WikiTree: its own login page, in a window of its own. The password is typed there
// and goes to WikiTree only. What comes back to the app is the login's cookies, which are handed
// to the page the login returns to and kept in memory by dna-api; nothing is written to disk.
const { BrowserWindow, session, shell } = require("electron");

const api = new URL(process.env.DNA_API_WIKITREE_URL || "https://api.wikitree.com/api.php");

/** Whether this address is WikiTree's login page, on the way there from the app. */
function isSignIn(url) {
  const u = new URL(url);
  return u.origin === api.origin && u.pathname === api.pathname && u.searchParams.get("action") === "clientLogin";
}

/** Opens WikiTree's login page over `parent`. When it returns to the app (`origin`), the window
 *  closes and `parent` goes on from there. */
function openSignIn(parent, origin, url) {
  const own = session.fromPartition(`wikitree-${Date.now()}`);      // in memory: not "persist:"
  const win = new BrowserWindow({
    parent, modal: true, width: 900, height: 760, autoHideMenuBar: true, title: `WikiTree (${api.host})`,
    webPreferences: { session: own, nodeIntegration: false, contextIsolation: true, sandbox: true },
  });
  const contents = win.webContents;
  win.on("page-title-updated", (event) => event.preventDefault());  // it says whose page this is

  const step = async (event, to) => {
    const u = new URL(to);
    if (u.origin === origin) {
      event.preventDefault();
      const cookies = await own.cookies.get({ url: api.href });
      const value = Buffer.from(JSON.stringify(Object.fromEntries(cookies.map((c) => [c.name, c.value])))).toString("base64url");
      await session.defaultSession.cookies.set({ url: origin, name: "wikitree_cookies", value, path: "/wikitree/signed-in", httpOnly: true, sameSite: "lax" });
      await own.clearStorageData();
      win.close();
      await parent.loadURL(to);
    } else if (u.origin !== api.origin) {                           // "Forgot your password?" and such
      event.preventDefault();
      if (/^https?:$/.test(u.protocol)) shell.openExternal(to);
    }
  };
  const go = (event, to) => { step(event, to).catch((e) => console.error(e)); };
  contents.on("will-navigate", go);
  contents.on("will-redirect", go);
  contents.setWindowOpenHandler(({ url: to }) => {
    if (/^https?:/.test(to)) shell.openExternal(to);
    return { action: "deny" };
  });
  win.loadURL(url).catch((e) => console.error(e));
}

module.exports = { isSignIn, openSignIn };
