"""Keeping the WikiTree data here up to date, in the background (never while a page waits).

- Someone who has died is added with a real WikiTree ID: they and all their
  ancestors on WikiTree are fetched, and the real profile takes the place of the stand-in.
- Somebody asks for a refresh, of one person with their ancestors or of everyone in the WikiTree
  tables: they are fetched again, and lines that WikiTree has since taken further back are followed.
  Nothing is refreshed unless somebody asks.
- Someone signs in to WikiTree: they, the living relatives whose profiles they can read there, and
  everyone above them are fetched. The living are kept as private people. The login is only in
  memory, so after a restart a refresh does without it, and leaves the living as they are.

What to do is a queue in the database (wikitree.fetch_jobs), worked through by one thread, so a
fetch cut off by closing the app goes on next time. Ancestors are fetched by asking for the parents
who are named by someone here and aren't here themselves, until there are none: so nobody is
fetched twice however many lines lead to them, and what is here says where to go on. When WikiTree can't be reached a job
waits and tries again, further apart each time.
"""
import logging
import threading
from contextlib import contextmanager

from .private import is_placeholder
from .tree import Tree, TreeUnavailable
from .wikitree_api import BATCH, NotOnWikiTree, WikiTreeApi, WikiTreeUnavailable

log = logging.getLogger(__name__)

RETRY_MINUTES = (1, 5, 15, 60, 180)     # then it counts as failed, until somebody asks again
LOOK_EVERY = 60                         # seconds between looks at whether something is due
STOP_WITHIN = 45                        # seconds that paused() waits for a request to finish


class StillFetching(Exception):
    """WikiTree is taking its time to answer, so the thread can't be paused."""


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

    @contextmanager
    def paused(self):
        """Nothing is fetched or saved meanwhile. What was under way goes on afterwards, from the
        queue as it then is."""
        thread = self._thread
        if thread:
            self.stop()
            thread.join(STOP_WITHIN)
            if thread.is_alive():
                self._stop.clear()
                raise StillFetching()
            self._thread = None
        try:
            yield
        finally:
            if thread:
                self._stop.clear()
                self.start()

    def _run(self) -> None:
        fresh = True
        while not self._stop.is_set():
            self._wake.clear()
            try:
                if fresh:
                    self.tree.requeue_fetch_jobs()       # cut off when the app last closed
                    fresh = False
                self.tree.queue_new_standins()
                while not self._stop.is_set() and self.work():
                    pass
            except TreeUnavailable as e:
                log.warning("WikiTree sync: the database is not available: %s", e)
            except Exception:
                log.exception("WikiTree sync")
            self._wake.wait(LOOK_EVERY)

    def work(self, only_people: bool = False) -> bool:
        """Do the next job in the queue that is due; False if there is none. `only_people`:
        not the refresh of everyone."""
        job = self.tree.next_fetch_job(only_people)
        if job is None:
            return False
        # going on with a job that was cut off: with its counts so far
        progress = {k: job[k] for k in ("total", "done", "added", "changed")} | {"saved": False}
        try:
            (self._ancestors if job["kind"] == "ancestors" else self._everyone)(job, progress)
        except WikiTreeUnavailable as e:
            # this one included; starting over if it got further this time
            tries = 1 if progress["saved"] else job["attempts"]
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

    def _save(self, progress: dict, rows: list[dict], moved: dict | None = None, asked: dict | None = None) -> None:
        out = self.tree.save_profiles(rows, moved or {}, asked or {})
        progress["added"] += out["added"]
        progress["changed"] += out["changed"]
        progress["saved"] = True
        self.changed()

    def _between(self, job: dict, progress: dict) -> None:
        """Between two requests of a long job: note how far it is, stop if the app is closing,
        and let people who were added in the meantime go first."""
        self.tree.update_fetch_job(job["job_id"], "running", progress)
        while not self._stop.is_set() and self.work(only_people=True):
            pass
        if self._stop.is_set():
            raise WikiTreeUnavailable("Stopped when the app closed.")

    def _ancestors(self, job: dict, progress: dict) -> None:
        key = job["wikitree_id"]
        if job["reason"] == "signed_in":
            self._family(job, progress)
            return
        who = self.wikitree.person(key)
        if who.get("is_living"):
            raise NotOnWikiTree(f"WikiTree has {who['wikitree_id']} as living, so nothing was fetched.")
        self._save(progress, [who], asked={key: who["id"]})
        progress["done"] = max(progress["done"], 1)
        if job["reason"] == "button":
            self._again(job, progress, self.tree.wikitree_ids(job["requested_at"], who["id"]))
        self._climb(job, progress, who["id"])
        progress["total"] = progress["done"]

    def _family(self, job: dict, progress: dict) -> None:
        """The person signed in, and everyone above them, living or not."""
        me = self.wikitree.member
        if not me or not self.wikitree.still_in():
            raise NotOnWikiTree("Sign in to WikiTree again to go on.")
        ids = sorted({me["id"], *self.tree.living_ids()})
        for i in range(0, len(ids), BATCH):
            rows, moved = self.wikitree.people(ids[i:i + BATCH])
            self._save(progress, rows, moved)
            progress["done"] = max(progress["done"], i + len(rows))
        self._climb(job, progress)
        progress["total"] = progress["done"]

    def _climb(self, job: dict, progress: dict, person: int | None = None) -> None:
        """Fetch the ancestors of this person, or (None) of anyone here, who aren't here yet."""
        asked: set[int] = set()         # those who don't come (private profiles) stay missing
        while True:
            self._between(job, progress)
            batch = [i for i in self.tree.missing_parents(person) if i not in asked][:BATCH]
            if not batch:
                return
            rows, moved = self.wikitree.people(batch)
            asked.update(batch)
            self._save(progress, rows, moved)
            progress["done"] += len(rows)

    def _everyone(self, job: dict, progress: dict) -> None:
        ids = self.tree.wikitree_ids(job["requested_at"])       # not again if it was cut off
        if self.wikitree.member and self.wikitree.still_in():
            ids += self.tree.living_ids()
        progress["done"] = 0
        self._again(job, progress, ids)
        self._climb(job, progress)
        progress["total"] = progress["done"]

    def _again(self, job: dict, progress: dict, ids: list[int]) -> None:
        """Fetch people who are here already."""
        progress["total"] = progress["done"] + len(ids)
        for i in range(0, len(ids), BATCH):
            self._between(job, progress)
            batch = ids[i:i + BATCH]
            self._save(progress, *self.wikitree.people(batch))
            progress["done"] += len(batch)
