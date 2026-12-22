"""Keeping the WikiTree data here up to date, in the background (never while a page waits).

- Someone who has died is added with a real WikiTree ID: they and DEPTH generations of their
  ancestors are fetched, and the real profile takes the place of the stand-in.
- Once a day everyone in the WikiTree tables is fetched again. What counts is a day since the
  last time, not an hour of the clock, so a computer that was off, or an app that was closed,
  catches up when it is next open.
- Either can be asked for from the app at any time.

What to do is a queue in the database (wikitree.fetch_jobs), worked through by one thread, so a
fetch cut off by closing the app starts again next time. When WikiTree can't be reached a job
waits and tries again, further apart each time.
"""
import logging
import threading

from .private import is_placeholder
from .tree import Tree, TreeUnavailable
from .wikitree_api import BATCH, NotOnWikiTree, WikiTreeApi, WikiTreeUnavailable

log = logging.getLogger(__name__)

DEPTH = 4
RETRY_MINUTES = (1, 5, 15, 60, 180)     # then it counts as failed, until the next daily refresh
LOOK_EVERY = 60                         # seconds between looks at whether something is due


class Sync:
    def __init__(self, tree: Tree, wikitree: WikiTreeApi | None, changed=lambda: None):
        """`wikitree` None: fetching is off. `changed` is called after people were saved."""
        self.tree, self.wikitree, self.changed = tree, wikitree, changed
        self._wake, self._stop = threading.Event(), threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def on(self) -> bool:
        return self.wikitree is not None

    # ---- asking for work -------------------------------------------------------------------

    def person_added(self, row: dict) -> None:
        """A private person was added or changed. Someone who has died, under a real WikiTree
        ID, is a stand-in: fetch the profile."""
        if self.on and not row["is_living"] and not is_placeholder(row["wikitree_id"]):
            self.ask(row["wikitree_id"], "added")

    def ask(self, wikitree_id: str | None, reason: str = "button") -> dict:
        """Queue a fetch of someone's ancestors, or (None) of everyone; one already waiting is
        moved to the front instead. Returns the job."""
        job = self.tree.add_fetch_job(wikitree_id, reason)
        self._wake.set()
        return job

    # ---- the thread ------------------------------------------------------------------------

    def start(self) -> None:
        if self.on and self._thread is None:
            self._thread = threading.Thread(target=self._run, name="wikitree-sync", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def _run(self) -> None:
        fresh = True
        while not self._stop.is_set():
            self._wake.clear()
            try:
                if fresh:
                    self.tree.requeue_fetch_jobs()       # cut off when the app last closed
                    fresh = False
                self.tree.queue_due_fetches()
                while not self._stop.is_set() and self.work():
                    pass
            except TreeUnavailable as e:
                log.warning("WikiTree sync: the database is not available: %s", e)
            except Exception:
                log.exception("WikiTree sync")
            self._wake.wait(LOOK_EVERY)

    def work(self) -> bool:
        """Do the next job in the queue that is due; False if there is none."""
        job = self.tree.next_fetch_job()
        if job is None:
            return False
        progress = {"total": None, "done": 0, "added": 0, "changed": 0}
        try:
            (self._ancestors if job["kind"] == "ancestors" else self._everyone)(job, progress)
        except WikiTreeUnavailable as e:
            tries = job["attempts"]             # this one included
            if tries <= len(RETRY_MINUTES):
                self.tree.update_fetch_job(job["job_id"], "queued", progress, str(e), RETRY_MINUTES[tries - 1])
            else:
                self.tree.update_fetch_job(job["job_id"], "failed", progress, str(e))
        except NotOnWikiTree as e:
            self.tree.update_fetch_job(job["job_id"], "failed", progress, str(e))
        except TreeUnavailable as e:
            # Usually the database is stopping, and this fails too (the job is then picked up
            # again at the next start). If not, the profiles could not be saved.
            self.tree.update_fetch_job(job["job_id"], "failed", progress, f"Could not save: {str(e)[:300]}")
        except Exception as e:
            log.exception("WikiTree sync: job %s", job["job_id"])
            self.tree.update_fetch_job(job["job_id"], "failed", progress, f"Something went wrong: {str(e)[:300]}")
        else:
            self.tree.update_fetch_job(job["job_id"], "done", progress)
        return True

    def _save(self, progress: dict, rows: list[dict], moved: dict | None = None, asked: dict | None = None) -> list[int]:
        out = self.tree.save_profiles(rows, moved or {}, asked or {})
        progress["added"] += out["added"]
        progress["changed"] += out["changed"]
        self.changed()
        return out["new_parents"]

    def _ancestors(self, job: dict, progress: dict) -> None:
        key = job["wikitree_id"]
        who, rows = self.wikitree.ancestors(key, DEPTH)
        if who.get("is_living"):
            raise NotOnWikiTree(f"WikiTree has {who['wikitree_id']} as living, so nothing was fetched.")
        progress["total"] = progress["done"] = len(rows)
        self._save(progress, rows, asked={key: who["id"]})

    def _everyone(self, job: dict, progress: dict) -> None:
        ids = self.tree.wikitree_ids()
        progress["total"] = len(ids)
        parents: set[int] = set()
        for i in range(0, len(ids), BATCH):
            if self._stop.is_set():
                raise WikiTreeUnavailable("Stopped when the app closed.")
            batch = ids[i:i + BATCH]
            rows, moved = self.wikitree.people(batch)
            parents.update(self._save(progress, rows, moved))
            progress["done"] += len(batch)
            self.tree.update_fetch_job(job["job_id"], "running", progress)
        # Parents that someone here has newly been given on WikiTree. (Not every parent who is
        # missing: that would grow the tree by a generation a day.)
        for p in sorted(parents):
            try:
                _, rows = self.wikitree.ancestors(str(p), DEPTH)
            except NotOnWikiTree:
                continue
            self._save(progress, rows)
