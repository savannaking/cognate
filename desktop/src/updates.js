// Finds and downloads new versions, from the Releases page on GitHub. Only the ordinary Windows version
// uses this: the Microsoft Store updates its own. Nothing here uses Electron itself, so
// test/updates.test.mjs can run it with a stand-in for `updater` (electron-updater's autoUpdater).
//
// A download has to match the checksum in latest.yml, which is published beside it.

class Updates {
  /** onReady(version) is called once a new version is downloaded and can be installed. */
  constructor({ updater, url, log = () => {}, onReady = () => {} }) {
    this.updater = updater;
    this.onReady = onReady;
    this.coming = null;   // the version being downloaded, or downloaded
    this.ready = null;    // the version that install() installs
    // Installed by install(), once the family tree's database has stopped, and not by the library.
    updater.autoInstallOnAppQuit = false;
    updater.autoDownload = true;
    // The library sends a random number that stays the same for each computer. Nobody needs it.
    updater.requestHeaders = { "x-user-staging-id": "none" };
    updater.logger = { info: log, warn: log, error: log };
    updater.on("error", () => {});   // logged by the library, and given to whoever called look()
    if (url) updater.setFeedURL({ provider: "generic", url });
  }

  /** Looks for a new version and starts downloading it. Returns which, or null if there is none. */
  async look() {
    if (this.coming) return this.coming;
    const found = await this.updater.checkForUpdates();
    if (!found?.isUpdateAvailable) return null;
    const { version } = found.updateInfo;
    if (!this.coming) {
      this.coming = version;
      found.downloadPromise.then(() => { this.ready = version; this.onReady(version); },
        () => { this.coming = null; });   // tried again at the next start, or when asked
    }
    return version;
  }

  /** Starts the installer. cognate has to close right after. With `reopen` the installer shows its
   *  progress and opens the new version; without, nothing is seen of it. */
  install({ reopen }) {
    this.updater.autoRunAppAfterInstall = reopen;
    this.updater.install(!reopen, reopen);
  }
}

module.exports = { Updates };
