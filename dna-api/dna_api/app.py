"""The HTTP API. openapi.yaml is the contract: it is what /openapi.json serves, and
tests/test_spec_matches.py checks these routes against it.

Run:  uvicorn dna_api.app:app --host 127.0.0.1 --port 8010
"""
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

import csv
import io
import json
import re
import tempfile
import uuid
from datetime import date

import anyio

import yaml
from fastapi import FastAPI, Path as PathParam, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response, StreamingResponse

from starlette.background import BackgroundTask

from . import reconstruct, relationships, sides, triangulate
from .backup import CHUNK, IN_MEMORY, BackupError, Backups, NotReplaced
from .pedigree import pedigree_csv, walk
from .segment_file import SegmentFileError, import_rows, read_upload, record_no_match
from .catalog import CatalogCache
from .changes import change_of
from .config import Settings
from .guard import THIS_COMPUTER, Guard
from .kit_edit import KitEditor, kit_detail_csv
from .kits import KIT_RE, SEGMENT_SITES, KitRecord, kit_label, kit_ref, person_name, split_list, testers
from .merge import Merger
from .matches import (matches_csv, merge_overlaps, paint, paint_csv, parse_chromosomes,
                      plan_downloads, plan_runs, segments_csv, summary)
from .overrides import ParentOverrides, overrides_csv
from .private import PARAMS, Invalid, PrivateTree, is_placeholder, people_csv
from .sync import StillFetching, Sync
from .tree import CHANGE, Tree, TreeUnavailable, make_tree
from .wikitree_api import NotSignedIn, WikiTreeApi, WikiTreeUnavailable

SPEC_PATH = Path(__file__).resolve().parent.parent / "openapi.yaml"
GED_ID = r"^[A-Za-z0-9]+$"
WIKITREE_ID = r"^.+-[0-9]+$"
KIT_OR_PERSON = r"^(?:[A-Za-z0-9]+|.+-[0-9]+)$"     # a kit, or a WikiTree ID


class Problem(Exception):
    def __init__(self, status: int, title: str, detail: str):
        self.status, self.title, self.detail = status, title, detail


def problem(status: int, title: str, detail: str) -> JSONResponse:
    return JSONResponse({"type": "about:blank", "title": title, "status": status, "detail": detail},
                        status_code=status, media_type="application/problem+json")


def kit_json(k: KitRecord) -> dict:
    out = {"kit_id": k.kit_id, "ged_id": k.ged_id, "first_name": k.first_name, "surname": k.surname,
           "wikitree_id": k.wikitree_id}
    if k.suffix:
        out["suffix"] = k.suffix
    if k.site:
        out["site"] = k.site
    out["managed"] = k.managed
    if k.y_haplogroup:
        out["y_haplogroup"] = k.y_haplogroup
    if k.mt_haplogroup:
        out["mt_haplogroup"] = k.mt_haplogroup
    if k.tags:
        out["tags"] = k.tags
    return out


KIT_COLUMNS = ("kit_id", "site", "managed", "ged_id", "first_name", "surname", "suffix", "wikitree_id",
               "y_haplogroup", "mt_haplogroup", "tags")


def kits_csv(rows: list[dict]) -> Response:
    """Kits as CSV (more compact than JSON): a header row, then one row per kit.
    Missing values are empty cells; tags are joined with ';'."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(KIT_COLUMNS)
    for r in rows:
        w.writerow([";".join(r.get(c) or []) if c == "tags"
                    else ("yes" if r.get(c) else "") if c == "managed"
                    else ("" if r.get(c) is None else r[c]) for c in KIT_COLUMNS])
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8")


def case_variants(wikitree_id: str) -> list[str]:
    """Spellings to try for an exact (indexed) database lookup: as given, and with each
    hyphen-separated name part capitalised (example-101 -> Example-101)."""
    name, _, num = wikitree_id.rpartition("-")
    parts = name.split("-")
    cap = "-".join(p[:1].upper() + p[1:] for p in parts)
    title = "-".join(p[:1].upper() + p[1:].lower() for p in parts)
    return list(dict.fromkeys(f"{n}-{num}" for n in (name, cap, title)))


def create_app(settings: Settings | None = None, tree: Tree | None = None) -> FastAPI:
    settings = settings or Settings()
    tree = tree or make_tree(settings)
    cache = CatalogCache(settings, tree)
    spec = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))

    sync = Sync(tree, WikiTreeApi(settings.wikitree_url) if settings.wikitree_url else None,
                changed=cache.invalidate)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        sync.start()                          # only when really served, so not in the tests
        yield
        sync.stop()

    app = FastAPI(title=spec["info"]["title"], version=spec["info"]["version"], lifespan=lifespan)
    app.state.cache = cache
    app.state.sync = sync
    app.state.tree = tree
    app.openapi = lambda: spec            # serve the hand-written contract

    @app.exception_handler(Problem)
    async def _problem(_: Request, e: Problem):
        return problem(e.status, e.title, e.detail)

    @app.middleware("http")
    async def _json_on_request(request: Request, call_next):
        """CSV by default (more compact than JSON); with `Accept: application/json` (the web
        app), a CSV response comes back as a JSON array of objects, one per row, keyed by the
        header (every value a string, blank cells "")."""
        response = await call_next(request)
        wants_json = "application/json" in request.headers.get("accept", "")
        if not wants_json or not response.headers.get("content-type", "").startswith("text/csv"):
            return response
        body = b"".join([chunk async for chunk in response.body_iterator]).decode("utf-8")
        rows = list(csv.DictReader(io.StringIO(body)))
        return JSONResponse(rows, status_code=response.status_code)

    @app.middleware("http")
    async def _name_the_change(request: Request, call_next):
        """What this request changes is recorded in the database under this name (undo)."""
        token = CHANGE.set(change_of(request.method, request.scope["path"], request.headers))
        try:
            return await call_next(request)
        finally:
            CHANGE.reset(token)

    @app.exception_handler(TreeUnavailable)
    async def _tree_down(_: Request, e: TreeUnavailable):
        return problem(503, "Tree database unavailable",
                       f"Could not query the database; is the tree-app-postgres container "
                       f"running? ({str(e)[:300]})")

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, e: RequestValidationError):
        msgs = []
        for err in e.errors():
            name = err["loc"][-1]
            got = err.get("input")
            if name in ("ged_id", "other_ged_id"):
                msgs.append(f"{name} must be letters and digits only; got {got!r}.")
            elif name == "kit":
                msgs.append(f"kit must be a GEDmatch kit number, or the kit_id of a kit not on "
                            f"GEDmatch; got {got!r}.")
            elif name in ("wikitree_id", "descendant_of", "father", "mother", "new_id"):
                msgs.append(f"{name} must be a WikiTree ID like Example-101; got {got!r}.")
            else:
                msgs.append(f"{name}: {err['msg']}; got {got!r}.")
        return problem(400, "Invalid parameter", " ".join(msgs))

    @app.get("/kits/all", operation_id="searchKits")
    def search_kits(
        descendant_of: Annotated[str | None, Query(pattern=WIKITREE_ID)] = None,
        surname: Annotated[str | None, Query(min_length=1)] = None,
        first_name: Annotated[str | None, Query(min_length=1)] = None,
        wikitree_id: Annotated[str | None, Query(pattern=WIKITREE_ID)] = None,
        tag: Annotated[str | None, Query(min_length=1)] = None,
        site: Annotated[str | None, Query(min_length=1)] = None,
        notes: Annotated[str | None, Query(min_length=1)] = None,
        managed: bool | None = None,
    ):
        cat = cache.get()
        kits = list(cat.kits.values())
        if descendant_of:
            if not cat.knows(descendant_of) and not tree.existing(case_variants(descendant_of)):
                raise Problem(404, "Person not found",
                              f"No person with wikitree_id {descendant_of!r} in the tree database "
                              f"or the kits table. WikiTree IDs look like Example-101; check "
                              f"the spelling and capitalisation.")
            x = descendant_of.lower()
            kits = [k for k in kits if k.wikitree_id and x in cat.ancestors(k.wikitree_id)]
        if wikitree_id:
            kits = [k for k in kits if k.wikitree_id and k.wikitree_id.lower() == wikitree_id.lower()]
        if tag:
            kits = [k for k in kits if any(t.casefold() == tag.casefold() for t in k.tags)]
        if site:
            s = site.strip().casefold()
            kits = [k for k in kits if (k.site or "none").casefold() == s]
        if managed is not None:
            kits = [k for k in kits if k.managed == managed]
        if notes:
            q = notes.casefold()
            hits = {r["kit_id"] for r in tree.kits() if q in (r.get("notes") or "").casefold()}
            kits = [k for k in kits if k.kit_id in hits]
        rows = [kit_json(k) for k in kits]
        if surname:
            rows = [r for r in rows if (r["surname"] or "").casefold() == surname.casefold()]
        if first_name:
            q = first_name.casefold()
            rows = [r for r in rows if r["first_name"] and
                    (r["first_name"].casefold() == q or q in r["first_name"].casefold().split())]
        return kits_csv(sorted(rows, key=lambda r: ((r["surname"] or "").casefold(),
                                                    (r["first_name"] or "").casefold(),
                                                    r["ged_id"] or "", r["kit_id"])))

    private = PrivateTree(tree)

    def unconnected() -> set[str]:
        """Private people with no parents recorded: the people a kit nobody is known for yet
        belongs to. They are left out wherever a tester's ancestry counts (triangulation's
        lines), as their kits would add nothing but blanks."""
        return {r["wikitree_id"] for r in private.all()
                if r.get("placeholder") and not r.get("father") and not r.get("mother")}

    @app.exception_handler(Invalid)
    async def _invalid_change(_: Request, e: Invalid):
        return problem(e.status, e.title, e.detail)

    def person_csv(row: dict, status: int = 200) -> Response:
        cache.invalidate()                    # parent links changed: re-read the ancestry
        return Response(people_csv([row]), status_code=status, media_type="text/csv; charset=utf-8")

    def values(**kw) -> dict[str, str]:
        out = {}
        for param, v in kw.items():
            if v is not None:
                out[PARAMS[param]] = ("true" if v else "false") if isinstance(v, bool) else v.strip()
        return out

    Name = Annotated[str | None, Query(min_length=1)]
    Sex = Annotated[str | None, Query(pattern=r"^[MFmf]$")]
    Year = Annotated[str | None, Query(pattern=r"^[0-9]{3,4}$")]
    Parent = Annotated[str | None, Query(pattern=WIKITREE_ID)]
    Kit = Annotated[str | None, Query(pattern=GED_ID)]
    PrivateId = Annotated[str, PathParam(pattern=WIKITREE_ID)]

    @app.get("/tree-private", operation_id="listPrivatePeople")
    def list_private_people():
        return Response(people_csv(private.all()), media_type="text/csv; charset=utf-8")

    @app.post("/tree-private", operation_id="addPrivatePerson", status_code=201)
    def add_private_person(wikitree_id: Parent = None, given_names: Name = None,
                           last_name_birth: Name = None, suffix: Name = None, sex: Sex = None,
                           birth_year: Year = None, is_living: bool | None = None,
                           father: Parent = None, mother: Parent = None, notes: Name = None):
        v = values(given_names=given_names, last_name_birth=last_name_birth, suffix=suffix, sex=sex,
                   birth_year=birth_year, is_living=is_living, father=father, mother=mother, notes=notes)
        row = private.add(wikitree_id, v)
        sync.person_added(row)
        return person_csv(row, 201)

    @app.patch("/tree-private/{wikitree_id}", operation_id="updatePrivatePerson")
    def update_private_person(wikitree_id: PrivateId, given_names: Name = None,
                              last_name_birth: Name = None, suffix: Name = None, sex: Sex = None,
                              birth_year: Year = None, is_living: bool | None = None,
                              father: Parent = None, mother: Parent = None, notes: Name = None,
                              clear: Name = None):
        v = values(given_names=given_names, last_name_birth=last_name_birth, suffix=suffix, sex=sex,
                   birth_year=birth_year, is_living=is_living, father=father, mother=mother, notes=notes)
        fields = [c.strip() for c in (clear or "").split(",") if c.strip()]
        row = private.update(wikitree_id, v, fields)
        if "is_living" in v:                  # they may have died since they were added
            sync.person_added(row)
        return person_csv(row)

    @app.delete("/tree-private/{wikitree_id}", operation_id="deletePrivatePerson")
    def delete_private_person(wikitree_id: PrivateId):
        w = private.one(wikitree_id)["wikitree_id"]
        private.delete(w)
        cache.invalidate()
        return {"deleted": w}

    @app.post("/tree-private/{wikitree_id}/rename", operation_id="renamePrivatePerson")
    def rename_private_person(wikitree_id: PrivateId,
                              new_id: Annotated[str, Query(pattern=WIKITREE_ID)]):
        row = private.rename(wikitree_id, new_id)
        sync.person_added(row)
        return person_csv(row)

    # ---- fetching from WikiTree --------------------------------------------------------------

    def fetching() -> None:
        if not sync.on:
            raise Problem(409, "Fetching is off", "DNA_API_WIKITREE_URL is set to nothing, so "
                                                  "nothing is fetched from WikiTree.")

    @app.get("/wikitree", operation_id="wikiTreeStatus")
    def wikitree_status():
        w = sync.wikitree
        return dict(tree.fetch_status(), on=sync.on,
                    signed_in=w.member["wikitree_id"] if w and w.member else None,
                    sign_in_url=w.sign_in_url if w else None)

    @app.post("/wikitree/session", operation_id="signInToWikiTree")
    async def sign_in_to_wikitree(request: Request):
        fetching()
        try:                                  # in the body: an address ends up in logs
            sent = json.loads(await request.body())
            code, cookies = sent["authcode"], sent.get("cookies") or {}
            if not (isinstance(code, str) and code and isinstance(cookies, dict)):
                raise ValueError
        except (ValueError, KeyError, TypeError, AttributeError):
            raise Problem(400, "Invalid request", "Send JSON with the authcode that WikiTree's login page "
                                                  "gave, and any cookies it left.") from None
        try:
            who = await anyio.to_thread.run_sync(
                sync.wikitree.sign_in, code, {str(k): str(v) for k, v in cookies.items()})
        except (NotSignedIn, WikiTreeUnavailable) as e:
            raise Problem(502, "Not signed in", str(e)) from e
        return {"signed_in": who["wikitree_id"]}

    @app.delete("/wikitree/session", operation_id="signOutOfWikiTree")
    def sign_out_of_wikitree():
        fetching()
        sync.wikitree.sign_out()
        return {"signed_in": None}

    @app.post("/wikitree/family", operation_id="fetchMyFamily", status_code=202)
    def fetch_my_family(already: Parent = None):
        fetching()
        me = sync.wikitree.member
        if not me:
            raise Problem(409, "Not signed in", "Sign in to WikiTree first.")
        if already and already.strip().casefold() != me["wikitree_id"].casefold():
            private.rename(already, me["wikitree_id"])
            cache.invalidate()
        return sync.ask(me["wikitree_id"], "signed_in")

    @app.post("/wikitree/refresh", operation_id="refreshWikiTree", status_code=202)
    def refresh_wikitree():
        fetching()
        return sync.ask(None)

    @app.get("/people/{wikitree_id}/wikitree", operation_id="wikiTreeStatusOfPerson")
    def wikitree_status_of_person(wikitree_id: PrivateId):
        return dict(tree.person_fetch(find_person(wikitree_id)["wikitree_id"]), on=sync.on)

    @app.post("/people/{wikitree_id}/wikitree", operation_id="fetchPersonFromWikiTree", status_code=202)
    def fetch_person_from_wikitree(wikitree_id: PrivateId):
        fetching()
        p = find_person(wikitree_id)
        if p["private"] and (p["is_living"] or is_placeholder(p["wikitree_id"])):
            raise Problem(400, "Not from WikiTree", f"{p['wikitree_id']} is a private person here, "
                          f"not a WikiTree profile. Only people who have died, under their real "
                          f"WikiTree ID, are fetched.")
        return sync.ask(p["wikitree_id"])

    # ---- merging a duplicate profile into the one that stays -------------------------------

    Person = Annotated[str, Query(pattern=WIKITREE_ID)]
    Fields = Annotated[str | None, Query(min_length=1)]

    def merger() -> Merger:
        return Merger(tree, private, find_person)

    @app.get("/merge/preview", operation_id="previewMerge")
    def preview_merge(duplicate: Person, survivor: Person):
        return merger().preview(duplicate.strip(), survivor.strip())

    @app.post("/merge", operation_id="mergePeople")
    def merge_people(duplicate: Person, survivor: Person, take: Fields = None, keep: Fields = None,
                     both: Fields = None):
        def names(v: str | None) -> list[str]:
            return [x.strip() for x in (v or "").split(",") if x.strip()]
        result = merger().merge(duplicate.strip(), survivor.strip(), names(take), names(keep),
                                names(both))
        cache.invalidate()                    # parent links and kits changed
        return result

    @app.get("/merges", operation_id="listMerges")
    def list_merges(wikitree_id: Parent = None):
        rows = [dict(m, summary="; ".join(f"{k}={v}" for k, v in (m.get("summary") or {}).items()
                                           if k not in ("merge_id", "merged_at") and v not in (0, False)))
                for m in tree.merges((wikitree_id or "").strip())]
        return csv_response(reconstruct.csv_text(("merge_id", "merged_at", "duplicate", "survivor",
                                                  "summary"), rows))

    # ---- undo -------------------------------------------------------------------------------

    @app.get("/changes", operation_id="listChanges")
    def list_changes(limit: Annotated[int, Query(ge=1, le=500)] = 100):
        return tree.changes(limit)

    def undo(change_id: uuid.UUID, again: bool) -> dict:
        out = tree.undo_change(str(change_id), again)
        if out.get("unknown"):
            raise Problem(404, "Change not found", "That change isn't in the list of recent changes any more.")
        if out.get("refused"):
            raise Problem(409, "Can't redo this" if again else "Can't undo this", out["refused"])
        cache.invalidate()
        for row in out.pop("restored"):
            sync.person_added(row)
        return out

    @app.post("/changes/{change_id}/undo", operation_id="undoChange")
    def undo_change(change_id: uuid.UUID):
        return undo(change_id, False)

    @app.post("/changes/{change_id}/redo", operation_id="redoChange")
    def redo_change(change_id: uuid.UUID):
        return undo(change_id, True)

    # ---- backups ----------------------------------------------------------------------------

    backups = Backups(settings.database_url, settings.changes_dir)
    app.state.backups = backups

    @app.exception_handler(BackupError)
    async def _not_a_backup(_: Request, e: BackupError):
        return problem(400, "Not restored", str(e))

    @asynccontextmanager
    async def uploaded(request: Request):
        with tempfile.SpooledTemporaryFile(IN_MEMORY) as f:
            async for data in request.stream():
                await anyio.to_thread.run_sync(f.write, data)
            f.seek(0)
            yield f

    def replace_tree(work) -> dict:
        try:
            with sync.paused():
                work()
                cache.invalidate()
        except NotReplaced:
            raise Problem(409, "There is a tree here already", "Restoring a backup replaces everything here. "
                                                               "Send replace=true to do that.") from None
        except StillFetching:
            raise Problem(409, "Not restored", "People are being fetched from WikiTree just now. "
                                               "Try again in a minute.") from None
        return backups.status()

    @app.get("/backup", operation_id="backupStatus")
    def backup_status():
        return backups.status()

    @app.get("/backup/file", operation_id="saveBackup")
    def save_backup():
        f = backups.save()
        return StreamingResponse(iter(lambda: f.read(CHUNK), b""), media_type="application/zip",
                                 background=BackgroundTask(f.close), headers={
            "content-disposition": f'attachment; filename="cognate-backup-{date.today().isoformat()}.zip"'})

    @app.post("/backup/saved", operation_id="backupSaved")
    def backup_saved():
        backups.saved()
        return backups.status()

    @app.post("/backup/check", operation_id="checkBackup")
    async def check_backup(request: Request):
        async with uploaded(request) as f:
            return await anyio.to_thread.run_sync(backups.check, f)

    @app.post("/backup/restore", operation_id="restoreBackup")
    async def restore_backup(request: Request, replace: bool = False):
        async with uploaded(request) as f:
            return await anyio.to_thread.run_sync(lambda: replace_tree(lambda: backups.restore(f, replace)))

    @app.post("/backup/switch-back", operation_id="switchBack")
    def switch_back():
        return replace_tree(backups.switch_back)

    # ---- parent overrides (links made on WikiTree that the WikiTree data doesn't have yet) ----------

    overrides = ParentOverrides(tree, case_variants)

    @app.get("/tree-overrides", operation_id="listParentOverrides")
    def list_parent_overrides():
        return Response(overrides_csv(overrides.all()), media_type="text/csv; charset=utf-8")

    @app.put("/tree-overrides/{wikitree_id}", operation_id="setParentOverride")
    def set_parent_override(wikitree_id: PrivateId, father: Parent = None, mother: Parent = None,
                            note: Name = None):
        row = overrides.set(wikitree_id, father and father.strip(), mother and mother.strip(),
                            note and note.strip())
        cache.invalidate()                    # parent links changed: re-read the ancestry
        return Response(overrides_csv([row]), media_type="text/csv; charset=utf-8")

    @app.delete("/tree-overrides/{wikitree_id}", operation_id="deleteParentOverride")
    def delete_parent_override(wikitree_id: PrivateId):
        w = overrides.delete(wikitree_id)
        cache.invalidate()
        return {"deleted": w}

    def csv_response(text: str, status: int = 200) -> Response:
        return Response(text, status_code=status, media_type="text/csv; charset=utf-8")

    @app.get("/tags", operation_id="listTags")
    def list_tags():
        out = io.StringIO()
        w = csv.writer(out, lineterminator="\n")
        w.writerow(["tag", "people"])
        w.writerows(tree.tags())
        return csv_response(out.getvalue())

    # ---- kits: one at a time ----------------------------------------------------------------

    editor = KitEditor(tree)
    KitPath = Annotated[str, PathParam(pattern=GED_ID)]

    def match_kit(kit: str) -> dict:
        """A kit that can have stored comparisons (a GEDmatch, MyHeritage or 23andMe kit), by the name
        it is given by; a 404 for a kit on a site whose downloads give no segments."""
        row = editor.one(kit)
        if (row.get("site") or "") not in SEGMENT_SITES:
            where = f"a {row['site']} kit" if row.get("site") else "a kit whose site is not recorded"
            raise Problem(404, "No comparisons on this site",
                          f"{kit_label(row).capitalize()} is {where}, and comparisons are stored "
                          f"for {', '.join(SEGMENT_SITES)} kits. Once the test is on one of "
                          f"those, add that kit to the same person (addKit).")
        return row

    def kit_values(**kw) -> dict[str, str]:
        return {k: ("true" if v else "false") if isinstance(v, bool) else v.strip()
                for k, v in kw.items() if v is not None}

    @app.post("/kits", operation_id="addKit", status_code=201)
    def add_kit(wikitree_id: Annotated[str, Query(pattern=WIKITREE_ID)], site: Name = None,
                ged_id: Kit = None, ancestry_id: Name = None, ftdna_kit: Name = None,
                mh_id: Name = None, y_haplogroup: Name = None, mt_haplogroup: Name = None, notes: Name = None,
                managed: bool | None = None):
        v = kit_values(ged_id=ged_id, ancestry_id=ancestry_id, ftdna_kit=ftdna_kit, mh_id=mh_id,
                       y_haplogroup=y_haplogroup, mt_haplogroup=mt_haplogroup, notes=notes,
                       managed=managed)
        row = editor.add(site, v, wikitree_id, case_variants(wikitree_id))
        cache.invalidate()
        return csv_response(kit_detail_csv([row]), 201)

    @app.get("/kits/{kit}", operation_id="getKit")
    def get_kit(kit: KitPath):
        return csv_response(kit_detail_csv([editor.one(kit)]))

    @app.patch("/kits/{kit}", operation_id="updateKit")
    def update_kit(kit: KitPath, ged_id: Kit = None, ancestry_id: Name = None, ftdna_kit: Name = None,
                   mh_id: Name = None, y_haplogroup: Name = None, mt_haplogroup: Name = None, notes: Name = None,
                   wikitree_id: Parent = None, clear: Name = None,
                   managed: bool | None = None):
        v = kit_values(ged_id=ged_id, ancestry_id=ancestry_id, ftdna_kit=ftdna_kit, mh_id=mh_id,
                       y_haplogroup=y_haplogroup, mt_haplogroup=mt_haplogroup, notes=notes,
                       managed=managed)
        fields = [c.strip() for c in (clear or "").split(",") if c.strip()]
        row = editor.update(kit, v, fields, wikitree_id, case_variants(wikitree_id) if wikitree_id else [])
        cache.invalidate()
        return csv_response(kit_detail_csv([row]))

    @app.delete("/kits/{kit}", operation_id="deleteKit")
    def delete_kit(kit: KitPath):
        row = editor.delete(kit)
        cache.invalidate()
        return {"deleted": row["kit_id"], "site": row.get("site") or "", "wikitree_id": row["wikitree_id"]}

    @app.patch("/people/{wikitree_id}/tags", operation_id="tagPerson")
    def tag_person(wikitree_id: PrivateId, add_tags: Name = None, remove_tags: Name = None):
        who, tags = editor.tag_person(wikitree_id, case_variants(wikitree_id),
                                      split_list(add_tags), split_list(remove_tags))
        cache.invalidate()
        out = io.StringIO()
        w = csv.writer(out, lineterminator="\n")
        w.writerow(["wikitree_id", "tags"])
        w.writerow([who, ";".join(tags)])
        return csv_response(out.getvalue())

    # ---- notes on a person --------------------------------------------------------------------

    def notes_response(who: str, notes: str) -> Response:
        out = io.StringIO()
        csv.writer(out, lineterminator="\n").writerows([["wikitree_id", "notes"], [who, notes]])
        return csv_response(out.getvalue())

    @app.put("/people/{wikitree_id}/notes", operation_id="setPersonNotes")
    def set_person_notes(wikitree_id: PrivateId, notes: Annotated[str, Query(min_length=1)]):
        notes = notes.strip()
        if not notes:
            raise Problem(400, "Invalid parameter", "Notes can't be blank. deletePersonNotes removes them.")
        p = find_person(wikitree_id)
        if p["private"]:
            private.update(p["wikitree_id"], {"notes": notes}, [])
        else:
            tree.set_person_notes(p["wikitree_id"], notes)
        return notes_response(p["wikitree_id"], notes)

    @app.delete("/people/{wikitree_id}/notes", operation_id="deletePersonNotes")
    def delete_person_notes(wikitree_id: PrivateId):
        p = find_person(wikitree_id)
        if not p.get("notes"):
            raise Problem(404, "No notes", f"There are no notes on {p['wikitree_id']}.")
        if p["private"]:
            private.update(p["wikitree_id"], {}, ["notes"])
        else:
            tree.delete_person_notes(p["wikitree_id"])
        return {"deleted": p["wikitree_id"]}

    # ---- matches and segments -----------------------------------------------------------------

    @app.get("/kits/{ged_id}/matches", operation_id="getKitMatches")
    def get_kit_matches(ged_id: KitPath, tag: Name = None):
        kits = {kit_ref(k): k for k in tree.kits()}
        ref = kit_ref(match_kit(ged_id))
        rows = []
        for m in tree.kit_matches(ref):
            other = kits.get(m["other"], {})
            if tag and not any(t.casefold() == tag.casefold() for t in other.get("tags") or []):
                continue
            rows.append({"ged_id": m["other"], "site": m.get("site") or "",
                         "first_name": other.get("first_name"), "surname": other.get("surname"),
                         "suffix": other.get("suffix"), "wikitree_id": other.get("wikitree_id"),
                         "checked": m.get("checked") or ""} | summary(m))
        rows.sort(key=lambda r: (-(float(r["total_cm"] or 0)), r["ged_id"]))
        return csv_response(matches_csv(rows))

    @app.get("/kits/{ged_id}/matches/{other_ged_id}", operation_id="getSharedSegments")
    def get_shared_segments(ged_id: KitPath, other_ged_id: KitPath):
        k1, k2 = match_kit(ged_id), match_kit(other_ged_id)
        a, b = kit_ref(k1), kit_ref(k2)
        m = next((m for m in tree.kit_matches(a) if m["other"] == b), None)
        if m is None:
            sites = "" if k1["site"] == k2["site"] else (
                f" {a} is a {k1['site']} kit and {b} a {k2['site']} one, and a comparison is one "
                f"site's reading of a pair, so each site's kits are compared among themselves.")
            raise Problem(404, "Not compared",
                          f"{a} and {b} have not been compared yet (no stored match either "
                          f"way).{sites}")
        return csv_response(segments_csv(merge_overlaps(m["segs"])))

    @app.get("/segments/paint", operation_id="paintSegments")
    def paint_segments(
        base: Annotated[str, Query(pattern=KIT_OR_PERSON)],
        tag: Annotated[list[str] | None, Query()] = None,
        kits: Annotated[str | None, Query(min_length=1)] = None,
        chromosomes: Annotated[str | None, Query(min_length=1)] = None,
        min_cm: Annotated[float, Query(ge=0)] = 7,
    ):
        cat = cache.get()
        if re.match(WIKITREE_ID, base):           # a person: every kit of theirs with segments
            mine = sorted((k for k in cat.kits.values() if k.wikitree_id
                           and k.wikitree_id.lower() == base.lower() and k.site in SEGMENT_SITES),
                          key=lambda k: k.kit_id)
            if not mine:
                raise Problem(404, "No kits to paint",
                              f"{base} has no {', '.join(SEGMENT_SITES[:-1])} or {SEGMENT_SITES[-1]} kit, so nothing has been "
                              f"compared with them.")
        else:
            ged = kit_ref(match_kit(base))
            mine = [next(k for k in cat.kits.values() if kit_ref(k) == ged)]
        try:
            chroms = parse_chromosomes(chromosomes)
        except ValueError as e:
            raise Problem(400, "Invalid parameter",
                          f"chromosomes must be 1-22 and X, separated by commas; got {str(e)!r}.")
        everyone = list(cat.kits.values())
        tags = {t.strip().casefold() for t in tag or [] if t.strip()}
        wanted = [x for x in re.split(r"[;,\s]+", kits or "") if x]
        chosen: dict[int, KitRecord] = {}
        if tags:
            for k in everyone:
                if tags & {t.casefold() for t in k.tags}:
                    chosen[k.kit_id] = k
        for x in wanted:
            if x.isdigit() or KIT_RE.match(x):
                found = [k for k in everyone if (str(k.kit_id) == x if x.isdigit()
                                                  else k.ged_id == x.upper())]
            else:
                found = [k for k in everyone if k.wikitree_id and k.wikitree_id.lower() == x.lower()]
            if not found:
                raise Problem(404, "Kit not found",
                              f"No kit {x!r}: kits are GEDmatch numbers, kit_ids, or the WikiTree ID "
                              f"of a person with a kit (searchKits lists them).")
            chosen |= {k.kit_id: k for k in found}
        found_matches = {(kit_ref(b), m["other"]): m for b in mine
                         for m in tree.kit_matches(kit_ref(b))}
        if not tags and not wanted:            # no set given: every kit it was compared with
            compared = {o for _, o in found_matches}
            chosen = {k.kit_id: k for k in everyone if kit_ref(k) in compared}
        return csv_response(paint_csv(paint(mine, list(chosen.values()), found_matches, chroms,
                                            min_cm)))

    @app.get("/segments/triangulated", operation_id="triangulatedSegments")
    def triangulated_segments(
        tag: Annotated[str | None, Query(min_length=1)] = None,
        descendant_of: Annotated[str | None, Query(pattern=WIKITREE_ID)] = None,
        min_cm: Annotated[float, Query(ge=1)] = 7,
        min_overlap: Annotated[float, Query(ge=0)] = 5,
        min_members: Annotated[int, Query(ge=3)] = 3,
        min_gens: Annotated[int | None, Query(ge=0)] = None,
        summary_only: Annotated[bool, Query(alias="summary")] = False,
        all_variants: Annotated[bool, Query()] = False,
    ):
        cat = cache.get()
        kits = list(cat.kits.values())
        if descendant_of:
            if not cat.knows(descendant_of) and not tree.existing(case_variants(descendant_of)):
                raise Problem(404, "Person not found",
                              f"No person with wikitree_id {descendant_of!r} in the tree database "
                              f"or the kits table.")
            x = descendant_of.lower()
            kits = [k for k in kits if k.wikitree_id and x in cat.ancestors(k.wikitree_id)]
        if tag:
            kits = [k for k in kits if any(t.casefold() == tag.casefold() for t in k.tags)]
        # comparisons come from the sites whose downloads give segments
        kits = [k for k in kits if (k.site or "") in SEGMENT_SITES]
        ids = sorted(kit_ref(k) for k in kits)
        # one member per tester: kits placed on the same person count once
        chosen = {k.kit_id for k in kits}
        people = [[k for k in t if k.kit_id in chosen] for t in testers(list(cat.kits.values()))]
        people = [t for t in people if t]
        if len(people) < min_members:
            raise Problem(404, "Not enough kits",
                          f"{len(ids)} kit(s) of {len(people)} tester(s) match, and a group needs "
                          f"{min_members}. searchKits lists the kits and their people's tags.")
        pairs = [(a, b) for i, a in enumerate(ids) for b in ids[i + 1:]]
        matches = triangulate.by_tester(tree.match_segments(pairs),
                                        [[kit_ref(k) for k in t] for t in people])
        by_chrom = triangulate.pair_segments(matches, min_cm)
        loose = unconnected()
        placed = {"=".join(kit_ref(k) for k in t): w for t in people
                  if (w := next((k.wikitree_id for k in t if k.wikitree_id), None)) and w not in loose}
        kids = triangulate.children_map(cat.parents)
        found = [triangulate.attribute(g, placed, cat, kids)
                 for g in triangulate.groups(by_chrom, int(min_overlap * 1e6), min_members)]
        if min_gens is not None:
            found = [g for g in found if g["gens"] != "" and g["gens"] >= min_gens]
        if not all_variants:
            found = triangulate.collapse(found)
        if summary_only:
            return csv_response(triangulate.csv_text(triangulate.SUMMARY_COLUMNS,
                                                     triangulate.summary_rows(found)))
        return csv_response(triangulate.csv_text(triangulate.SEGMENT_COLUMNS,
                                                 triangulate.rows(found)))

    def _who(k) -> str:
        name = person_name(k)
        wt = k.get("wikitree_id")
        return f"{name} ({wt})" if name and wt else name or wt or ""

    def plan_one_at_a_time(site: str, label: str, as_json: bool):
        """The worklist for a site where a comparison is one pair at a time (MyHeritage: one
        match page, one download). Your own tests there (managed) are the side a download comes
        off; every other kit of the tag group on the site is listed with the ones it needs."""
        rows = [k for k in tree.kits() if (k.get("site") or "") == site]
        mine = sorted((k for k in rows if k.get("managed")), key=lambda k: k["kit_id"])
        if not mine:
            raise Problem(404, "None of your tests are on this site",
                          f"No {site} kit is marked as a test you administer, so there is nothing to "
                          f"compare from. Mark them with updateKit (managed=true).")
        others = [k for k in rows if not k.get("managed")
                  and any(t.casefold() == label.casefold() for t in k.get("tags") or [])]
        by_ref = {kit_ref(k): k for k in rows}
        refs_mine = [kit_ref(k) for k in mine]
        refs_other = [kit_ref(k) for k in others]
        settled = tree.settled_pairs(refs_mine + refs_other)
        todo = plan_downloads(refs_mine, sorted(refs_other, key=lambda r: by_ref[r]["kit_id"]), settled)
        pairs = sum(len(v) for _, v in todo)
        if as_json:
            return {"site": site, "tag": label, "mine": [{"kit": r, "who": _who(by_ref[r])} for r in refs_mine],
                    "kit_count": len(others), "missing_pairs": pairs,
                    "downloads": [{"kit": r, "who": _who(by_ref[r]), "from": v} for r, v in todo]}
        if not others:
            return Response(f"No {site} kit outside your own {len(mine)} test(s) there belongs to "
                            f"anyone tagged {label}.\n", media_type="text/plain")
        if not todo:
            return Response(f"All {len(others)} {label} kit(s) on {site} have been compared with "
                            f"your own {len(mine)} test(s) there.\n", media_type="text/plain")
        lines = [f"your {site} tests: " + ", ".join(f"{r} {_who(by_ref[r])}" for r in refs_mine), "",
                 "kit\twho\tdownload against"]
        lines += [f"{r}\t{_who(by_ref[r])}\t{','.join(v)}" for r, v in todo]
        lines += ["", f"{pairs} match page(s) to download: open each kit's match page from the "
                      f"listed test(s) and import the segment file (the kits are read off the "
                      f"file's names, so there is nothing to type)."]
        return Response("\n".join(lines) + "\n", media_type="text/plain")

    @app.get("/comparisons/plan", operation_id="planComparisons")
    def plan_comparisons(request: Request, tag: Annotated[str, Query(min_length=1)],
                         site: Annotated[str | None, Query(min_length=1)] = None):
        as_json = "application/json" in request.headers.get("accept", "")
        where = (site or "GEDmatch").strip()
        hit = next((x for x in SEGMENT_SITES if x.casefold() == where.casefold()), None)
        if hit is None:
            raise Problem(400, "Invalid parameter",
                          f"site must be one of {', '.join(SEGMENT_SITES)}: those are the sites "
                          f"whose downloads give segments; got {site!r}.")
        tagged = [k for k in tree.kits() if (k.get("site") or "") == hit
                  and any(t.casefold() == tag.casefold() for t in k.get("tags") or [])]
        if not tagged:
            raise Problem(404, "Tag not found",
                          f"No {hit} kit's person is tagged {tag!r}. searchKits lists the kits and "
                          f"their people's tags; listTags lists the tags.")
        label = next(t for t in tagged[0]["tags"] if t.casefold() == tag.casefold())
        if hit != "GEDmatch":
            return plan_one_at_a_time(hit, label, as_json)
        ids = [k["ged_id"] for k in tagged]
        enter, runs = plan_runs(ids, tree.settled_pairs(ids))
        by_id = {k["ged_id"]: k for k in tagged}
        who = _who

        if as_json:                           # the web app; the same content as the text
            return {"site": "GEDmatch", "tag": label, "kit_count": len(ids), "kits": enter,
                    "missing_pairs": sum(n for _, n in runs),
                    "runs": [{"run": i, "first": k, "new_pairs": n, "who": who(by_id[k]),
                              "wikitree_id": by_id[k].get("wikitree_id")}
                             for i, (k, n) in enumerate(runs, 1)]}
        if not runs:
            return Response(f"All {len(ids) * (len(ids) - 1) // 2} pairs among the {len(ids)} "
                            f"{label} kits are compared.\n", media_type="text/plain")
        lines = [f"kits ({len(enter)}): {','.join(enter)}", "",
                 "run\tfirst\tnew pairs\twho"]
        lines += [f"{i}\t{k}\t{n}\t{who(by_id[k])}" for i, (k, n) in enumerate(runs, 1)]
        lines += ["", f"{sum(n for _, n in runs)} pairs still to compare among the {len(ids)} "
                      f"{label} kits."]
        return Response("\n".join(lines) + "\n", media_type="text/plain")

    # ---- segment downloads ------------------------------------------------------------------

    @app.post("/segments/import", operation_id="importSegments")
    async def import_segments(request: Request,
                              kits: Annotated[str | None, Query(min_length=1)] = None,
                              mine: Annotated[str | None, Query(min_length=1)] = None,
                              match: Annotated[str | None, Query(min_length=1)] = None,
                              dry_run: bool = False):
        text = (await request.body()).decode("utf-8-sig", "replace")
        try:
            out = await anyio.to_thread.run_sync(
                lambda: import_rows(read_upload(text), kits, tree, dry_run,
                                    mine=mine, match=match))
        except SegmentFileError as e:
            raise Problem(400, "Segment file not imported", str(e))
        if not dry_run:
            cache.invalidate()
        return out

    @app.post("/segments/no-match", operation_id="recordNoMatch")
    def no_match(mine: Annotated[str, Query(min_length=1)],
                 match: Annotated[str, Query(min_length=1)],
                 dry_run: bool = False):
        try:
            out = record_no_match(mine, match, tree, dry_run)
        except SegmentFileError as e:
            raise Problem(400, "No match not recorded", str(e))
        if not dry_run:
            cache.invalidate()
        return out

    # ---- people as one tree ------------------------------------------------------------------

    def find_person(wikitree_id: str) -> dict:
        p = next((x for x in map(tree.person, case_variants(wikitree_id)) if x), None)
        if p is None:
            priv = next((r["wikitree_id"] for r in private.all()
                         if r["wikitree_id"].casefold() == wikitree_id.casefold()), None)
            p = tree.person(priv) if priv else None
        if p is None:
            raise Problem(404, "Person not found",
                          f"No person with wikitree_id {wikitree_id!r} in the WikiTree data or the "
                          f"private people. Check the spelling and capitalisation.")
        return p

    def ged_ids_by_person() -> dict[str, list[str]]:
        out = {}
        for k in tree.kits():
            if k.get("wikitree_id") and k["ged_id"]:
                out.setdefault(k["wikitree_id"], []).append(k["ged_id"])
        return {w: sorted(v) for w, v in out.items()}

    SUMMARY_COLUMNS = ("wikitree_id", "private", "placeholder", "given_names", "last_name_birth",
                       "last_name_current", "suffix", "sex", "birth_date", "death_date", "birth_place",
                       "death_place", "is_living", "father", "mother", "ged_ids")

    def people_csv_response(rows: list[dict]) -> Response:
        kits = ged_ids_by_person()
        buf = io.StringIO()
        out = csv.writer(buf, lineterminator="\n")
        out.writerow(SUMMARY_COLUMNS)
        for r in rows:
            r = dict(r, ged_ids=";".join(kits.get(r["wikitree_id"], [])))
            out.writerow([("yes" if r.get(c) else "no") if c in ("private", "placeholder", "is_living")
                          else "" if r.get(c) is None else r[c] for c in SUMMARY_COLUMNS])
        return csv_response(buf.getvalue())

    @app.get("/people/search", operation_id="searchPeople")
    def search_people(surname: Annotated[str, Query(min_length=1, pattern=r"^[^*]+\*?$")],
                      given: Name = None,
                      born_from: Annotated[int | None, Query(ge=0, le=2100)] = None,
                      born_to: Annotated[int | None, Query(ge=0, le=2100)] = None,
                      place: Annotated[str | None, Query(min_length=2)] = None,
                      limit: Annotated[int, Query(ge=1, le=500)] = 200):
        if surname.endswith("*") and len(surname.strip()) < 3:
            raise Problem(400, "Invalid parameter",
                          "A surname prefix needs at least two letters before the * (Bi*).")
        return people_csv_response(tree.search_people({"surname": surname, "given": given,
                                               "born_from": born_from, "born_to": born_to,
                                               "place": place, "limit": limit}))

    @app.get("/people", operation_id="getPeople")
    def get_people(ids: Annotated[str, Query(min_length=1)]):
        want = [w.strip() for w in re.split(r"[;,]", ids) if w.strip()]
        if len(want) > 500:
            raise Problem(400, "Invalid parameter", "At most 500 ids at a time.")
        rows = {r["wikitree_id"]: r for r in tree.people_details(want)}
        return people_csv_response([rows[w] for w in dict.fromkeys(want) if w in rows])

    @app.get("/people/{wikitree_id}/pedigree", operation_id="getPedigree")
    def get_pedigree(wikitree_id: PrivateId,
                     generations: Annotated[int, Query(ge=1, le=12)] = 5):
        root = find_person(wikitree_id)["wikitree_id"]
        parents = {p.wikitree_id: (p.father, p.mother) for p in tree.ancestry([root])}
        places = walk(parents, root, generations)
        ids = list(dict.fromkeys(w for _, _, w in places))
        details = {r["wikitree_id"]: r for r in tree.people_details(ids)}
        return csv_response(pedigree_csv(places, details, ged_ids_by_person()))

    def two_trees(a: str, b: str) -> tuple[dict, dict, dict]:
        """The tree above two people as (parents, spelling, names), read in one query."""
        parents: dict[str, set[str]] = {}
        spelling: dict[str, str] = {}
        names: dict[str, str] = {}
        for p in tree.ancestry([a, b]):
            w = p.wikitree_id.lower()
            parents.setdefault(w, set()).update(x.lower() for x in (p.father, p.mother) if x)
            spelling[w] = p.wikitree_id
            names[w] = " ".join(x for x in (p.given_names, p.last_name_birth) if x)
        return parents, spelling, names

    @app.get("/relationships", operation_id="findRelationships")
    def find_relationships(a: Annotated[str, Query(pattern=WIKITREE_ID)],
                           b: Annotated[str, Query(pattern=WIKITREE_ID)],
                           max_gens: Annotated[int, Query(ge=1, le=20)] = 15):
        left, right = find_person(a)["wikitree_id"], find_person(b)["wikitree_id"]
        parents, spelling, names = two_trees(left, right)
        found = relationships.lines(parents, left, right, max_gens)
        rows_ = relationships.rows(found, lambda w: spelling.get(w, w),
                                   lambda w: names.get(w) or spelling.get(w, w))
        return csv_response(relationships.csv_text(relationships.RELATIONSHIP_COLUMNS, rows_))

    @app.get("/people/{wikitree_id}/tree-completeness", operation_id="treeCompleteness")
    def tree_completeness(wikitree_id: PrivateId,
                          generations: Annotated[int, Query(ge=1, le=12)] = 8):
        root = find_person(wikitree_id)["wikitree_id"]
        parents = {p.wikitree_id.lower(): {x.lower() for x in (p.father, p.mother) if x}
                   for p in tree.ancestry([root])}
        by_gen = relationships.places(parents, root, generations)
        return csv_response(relationships.csv_text(relationships.COMPLETENESS_COLUMNS,
                                                   relationships.completeness_rows(by_gen)))

    def reconstruct_for(base: str, min_cm: float, max_gens: int, save: bool = True,
                        min_overlap: float = 10.0):
        """Walk every segment the base person shares with a placed match up their tree, and
        store what can be said about where it came from. Returns the assignments, the
        comparisons that would have broken a tie but are not downloaded, and the working
        behind the sides (the nodes, how they were sorted, and every statement with whether
        it was applied)."""
        cat = cache.get()
        low = base.lower()
        placed = {k.kit_id: (k.wikitree_id or "").lower() for k in cat.kits.values()
                  if (k.site or "") in SEGMENT_SITES}
        mine = [k for k in cat.kits.values() if k.kit_id in placed and placed[k.kit_id] == low]
        if not mine:
            raise Problem(404, "No kits to work from",
                          f"{base} has no kit on a site that gives segments "
                          f"({', '.join(sorted(SEGMENT_SITES))}), so there is nothing to walk up.")
        mine_refs = {kit_ref(k): k for k in mine}
        # every comparison in the database, not only mine: breaking a tie at a fork needs the
        # matches' comparisons with each other
        rows = tree.kit_segments()
        ref_person = {kit_ref(k): (k.wikitree_id or "").lower() for k in cat.kits.values()}

        shared: dict[tuple[str, str], list[tuple[int, int, int]]] = {}
        compared: set[tuple[str, str]] = set()
        mine_segments: list[dict] = []
        for r in rows:
            a, b = ref_person.get(r["ref_1"], ""), ref_person.get(r["ref_2"], "")
            if not a or not b or a == b:
                continue
            # "compared" has to mean the segments are known, because every conclusion drawn
            # from not sharing a stretch rests on it. A pair with a total and no segments
            # stored -- read off a matrix or a match list, never downloaded -- is not that:
            # they do share DNA, and where is exactly what has not been looked at.
            if r["segment_id"] or not float(r["total_cm"] or 0):
                compared.add((a, b))
                compared.add((b, a))
            if not r["segment_id"]:
                continue
            chrom, span = int(r["chromosome"]), (int(r["start_pos"]), int(r["end_pos"]))
            shared.setdefault((a, b), []).append((chrom, *span))
            shared.setdefault((b, a), []).append((chrom, *span))
            for near, far in ((r["ref_1"], r["ref_2"]), (r["ref_2"], r["ref_1"])):
                other = ref_person.get(far, "")
                if (near in mine_refs and other and other != low
                        and chrom != 23 and float(r["cm"]) >= min_cm):
                    mine_segments.append({"match": other, "chromosome": chrom,
                                          "start_pos": span[0], "end_pos": span[1],
                                          "cm": float(r["cm"]), "segment_id": int(r["segment_id"]),
                                          "base_kit_id": mine_refs[near].kit_id})
        carriage = reconstruct.Carriage(shared, compared)
        memo: dict = {}
        ancestors = lambda w: relationships.ancestors_of(cat.parents, w, memo)   # noqa: E731
        lines_memo: dict[str, list[list[str]]] = {}

        def lines_of(who: str) -> list[list[str]]:
            """Every line the base person and this match share."""
            if who not in lines_memo:
                lines_memo[who] = [ln["heads"] for ln in
                                   relationships.lines(cat.parents, base, who, 15)]
            return lines_memo[who]

        def a_match(who: str) -> bool:
            """Someone else's DNA, not the tester's own and not their ancestors'."""
            return who != low and low not in ancestors(who) and who not in ancestors(low)

        by_chrom: dict[int, list[dict]] = {}
        for seg in mine_segments:
            by_chrom.setdefault(seg["chromosome"], []).append(seg)
        gaps: dict[tuple[str, str], set[str]] = {}

        def resolver(match: str):
            """Break a tie at a fork with a third person on only one of the lines, who shares
            the stretch with the tester and with this match."""
            def resolve(current: str, candidates: set[str], chrom: int, span: tuple[int, int]):
                votes: dict[str, set[tuple[str, str]]] = {}
                for other in by_chrom.get(chrom, ()):
                    third = other["match"]
                    if third == match or not a_match(third):
                        continue
                    if not reconstruct.overlapping(span, (other["start_pos"], other["end_pos"])):
                        continue
                    side = reconstruct.through(cat.parents, current, lines_of(third), ancestors)
                    if len(side) != 1 or not side <= candidates:
                        continue
                    if carriage.carries(match, third, chrom, span) is not True:
                        if (match, third) not in compared:
                            # a comparison that would have decided this, but is not downloaded
                            gaps.setdefault(tuple(sorted((match, third))), set()).add(current)
                        continue
                    who = next(iter(side))
                    votes.setdefault(who, set())
                    for heads in lines_of(third):
                        for head in heads:
                            votes[who] |= {(head, c) for c in reconstruct.children_through(
                                cat.parents, head, third, ancestors)}
                if len(votes) != 1:
                    return None                  # nothing to say, or two people disagreeing
                [(who, branches)] = votes.items()
                return who, len(branches)
            return resolve

        # which copy of each chromosome a segment sits on, measured against a tested child
        tested = {p for p in placed.values() if p}
        child = reconstruct.reference_child(cat.parents, low, tested, compared)
        child_kit = next((kit_ref(k) for k in cat.kits.values()
                          if (k.wikitree_id or "").lower() == child), "")

        child_lines: dict[str, bool] = {}
        other_parents = cat.parents.get(child, set()) - {low}

        def through_other_parent(match: str) -> bool:
            """Whether the match is related to the child through its other parent, in which
            case sharing with the child says nothing about the tester's two copies."""
            if match not in child_lines:
                heads = [ln["heads"] for ln in
                         relationships.lines(cat.parents, child, match, 15)]
                side = reconstruct.through(cat.parents, child, heads, ancestors)
                child_lines[match] = bool(side & other_parents)
            return child_lines[match]

        for seg in mine_segments:
            seg["copy"] = ""
            if not child or seg["match"] == child:
                continue
            seg["copy"] = reconstruct.copy_of(carriage, child, seg["match"], seg["chromosome"],
                                              (seg["start_pos"], seg["end_pos"]),
                                              through_other_parent(seg["match"]))
            if not seg["copy"] and (seg["match"], child) not in compared:
                # comparing these two would put this segment on one copy or the other
                gaps.setdefault(tuple(sorted((seg["match"], child))), set()).add(low)

        found = []
        unplaced = []
        for seg in mine_segments:
            match = seg["match"]
            if not a_match(match):
                continue
            steps = reconstruct.path(low, match, seg["chromosome"],
                                     (seg["start_pos"], seg["end_pos"]), cat.parents, carriage,
                                     lines_of(match), ancestors, max_gens, resolver(match))
            for who, method, branches in steps:
                found.append(seg | {"ancestor": who, "method": method, "branches": branches,
                                    "shared": lines_of(match)})
            if not steps:
                unplaced.append(seg)
        out = reconstruct.assignments(found, cat.parents, ancestors)

        # a segment the walk could not place still has a side if its copy is pinned: the same
        # copy as a parent's segment is that parent, the other copy is the other parent
        pinned = reconstruct.pins(out, cat.parents, low)
        for seg in unplaced:
            side = reconstruct.side_from_copy(pinned, cat.parents, low, seg["chromosome"],
                                              (seg["start_pos"], seg["end_pos"]), seg["copy"])
            if not side:
                continue
            steps = [(side, "copy", None)] + reconstruct.path(
                side, seg["match"], seg["chromosome"], (seg["start_pos"], seg["end_pos"]),
                cat.parents, carriage, lines_of(seg["match"]), ancestors, max_gens - 1,
                resolver(seg["match"]))
            more = [seg | {"ancestor": who, "method": method, "branches": branches,
                           "shared": lines_of(seg["match"])} for who, method, branches in steps]
            out += [r | {"confidence": "confirmed", "lines": None} if r["method"] == "copy"
                    else r for r in reconstruct.assignments(more, cat.parents, ancestors)]

        # which copy of each chromosome every segment sits on, from what the matches share
        # with each other and, more often, do not (sides.py)
        nodes = [s for s in mine_segments if a_match(s["match"])]
        node_at = {(s["segment_id"], s["base_kit_id"]): n for n, s in enumerate(nodes)}
        pair = sorted(cat.parents.get(low, set()))

        def share_with(a: str, b: str, chrom: int, start: int, end: int) -> bool | None:
            """Whether these two matches share this stretch with each other. Part of it is no
            answer: a comparison that stops inside the stretch is a crossover in one of their
            own lines, not a statement about the whole of it."""
            got = carriage.share(a, b, chrom, (start, end))
            if got is None or 0 < got < 0.5:
                return None
            return got >= 0.5

        rules = sides.constraints(nodes, share_with, min_overlap)
        placed, clashes = sides.solve(nodes, rules)
        anchors: dict[int, str] = {}
        for r in out:
            at = node_at.get((r["segment_id"], r["base_kit_id"]))
            if at is None or at in anchors or r["confidence"] != "confirmed":
                continue
            who = next((p for p in pair
                        if reconstruct.reaches(ancestors, p, r["ancestor"])), "")
            if who:
                anchors[at] = who
        labelled, split = sides.label(nodes, placed, anchors, pair)
        clusters = sides.cluster_names(nodes, placed)

        # a segment the walk could not place and no copy pinned still has a side when its
        # cluster was anchored: carry on up the tree from that parent
        done = {(r["segment_id"], r["base_kit_id"]) for r in out}
        for seg in unplaced:
            at = node_at.get((seg["segment_id"], seg["base_kit_id"]))
            got = labelled.get(at) if at is not None else None
            if not got or (seg["segment_id"], seg["base_kit_id"]) in done:
                continue
            steps = [(got["side"], "side", None)] + reconstruct.path(
                got["side"], seg["match"], seg["chromosome"],
                (seg["start_pos"], seg["end_pos"]), cat.parents, carriage,
                lines_of(seg["match"]), ancestors, max_gens - 1, resolver(seg["match"]))
            more = [seg | {"ancestor": who, "method": method, "branches": branches,
                           "shared": lines_of(seg["match"])} for who, method, branches in steps]
            settled = "confirmed" if got["strength"] == "firm" else "provisional"
            out += [r | {"confidence": settled, "lines": None} if r["method"] == "side"
                    else r for r in reconstruct.assignments(more, cat.parents, ancestors)]

        side_rows = [{"base_kit_id": nodes[n]["base_kit_id"],
                      "segment_id": nodes[n]["segment_id"],
                      "cluster": clusters.get(n) or None,
                      "side": cat.spelling(labelled[n]["side"]) if n in labelled else None,
                      "strength": labelled[n]["strength"] if n in labelled else None,
                      "firm_links": p["firm_links"], "soft_links": p["soft_links"]}
                     for n, p in sorted(placed.items())
                     if clusters.get(n) or n in labelled]
        side_clashes = [
            {"base_kit_id": nodes[c["a"]]["base_kit_id"],
             "segment_a": nodes[c["a"]]["segment_id"], "segment_b": nodes[c["b"]]["segment_id"],
             "chromosome": nodes[c["a"]]["chromosome"],
             "start_pos": c.get("start_pos", min(nodes[c["a"]]["start_pos"],
                                                 nodes[c["b"]]["start_pos"])),
             "end_pos": c.get("end_pos", max(nodes[c["a"]]["end_pos"],
                                             nodes[c["b"]]["end_pos"])),
             "overlap_cm": c.get("overlap_cm", 0), "says": c["says"], "against": c["against"]}
            for c in [x | {"says": "same" if x["says"] == sides.SAME else "opposite"}
                      for x in clashes] + split]
        if save:
            tree.clear_reconstruction([k.kit_id for k in mine])
            tree.save_reconstruction(min_cm, max_gens,
                                     [{"ancestor": cat.spelling(r["ancestor"]),
                                       "segment_id": r["segment_id"], "base_kit_id": r["base_kit_id"],
                                       "method": r["method"], "confidence": r["confidence"],
                                       "lines": r["lines"], "copy": r.get("copy") or None,
                                       "reference_kit": child_kit if r.get("copy") else None}
                                      for r in out])
            tree.prune_reconstructions()
            tree.save_segment_sides([k.kit_id for k in mine], side_rows, side_clashes)
        dropped = {(c["a"], c["b"]) for c in clashes}
        working = {"nodes": nodes, "placed": placed, "clusters": clusters,
                   "labelled": labelled,
                   "rules": [r | {"applied": (r["a"], r["b"]) not in dropped} for r in rules]}
        return out, gaps, working

    def tested() -> set[str]:
        """Everyone with a kit on a site that gives segments, lower-cased.

        Their DNA is in the system, so there is nothing to reconstruct: what a descendant's
        matches could say about them, their own kit says outright. The walk already works
        this way — a tested parent who shares a stretch with the match is the 'parent' rule,
        and one who does not rules their side out — so this only keeps them out of the
        reconstructions. The per-segment rows naming them stay: which parent a stretch came
        from is what chromosomeSides is built on."""
        return {(k.wikitree_id or "").lower() for k in cache.get().kits.values()
                if (k.site or "") in SEGMENT_SITES and k.wikitree_id}

    def reconstruction_summary(rows: list[dict], gens: dict[str, int] | None = None) -> str:
        """One row per ancestor: how much of them has been put back together."""
        have_dna = tested()
        by_person: dict[str, list[dict]] = {}
        for r in rows:
            if r["ancestor"].lower() in have_dna:
                continue
            by_person.setdefault(r["ancestor"], []).append(r)
        names = {p["wikitree_id"]: p for p in tree.people_details(sorted(by_person))}
        out = []
        for who, rs in by_person.items():
            p = names.get(who, {})
            out.append({"ancestor": who,
                        "name": " ".join(x for x in (p.get("given_names"), p.get("last_name_birth")) if x),
                        "gens": (gens or {}).get(who.lower(), ""),
                        "segments": len(rs), "cm": reconstruct.merged_cm(rs),
                        "confirmed": sum(1 for r in rs if r["confidence"] == "confirmed"),
                        "provisional": sum(1 for r in rs if r["confidence"] == "provisional"),
                        "built_at": rs[0].get("built_at", "")})
        out.sort(key=lambda r: (-r["cm"], r["ancestor"]))
        return reconstruct.csv_text(reconstruct.SUMMARY_COLUMNS, out)

    @app.post("/people/{wikitree_id}/reconstruct", operation_id="reconstructAncestors")
    def reconstruct_ancestors(wikitree_id: PrivateId,
                              min_cm: Annotated[float, Query(ge=1)] = 7,
                              max_gens: Annotated[int, Query(ge=1, le=15)] = 15,
                              min_overlap: Annotated[float, Query(ge=0)] = 10):
        base = find_person(wikitree_id)["wikitree_id"]
        out, _, _ = reconstruct_for(base, min_cm, max_gens, min_overlap=min_overlap)
        cat = cache.get()
        gens = relationships.climb(cat.parents, base, max_gens)
        return csv_response(reconstruction_summary(
            [r | {"ancestor": cat.spelling(r["ancestor"])} for r in out], gens))

    @app.get("/people/{wikitree_id}/reconstruction-gaps", operation_id="reconstructionGaps")
    def reconstruction_gaps(wikitree_id: PrivateId,
                            min_cm: Annotated[float, Query(ge=1)] = 7,
                            max_gens: Annotated[int, Query(ge=1, le=15)] = 15):
        base = find_person(wikitree_id)["wikitree_id"]
        _, gaps, _ = reconstruct_for(base, min_cm, max_gens, save=False)
        cat = cache.get()
        kits_of: dict[str, list[str]] = {}
        for k in cat.kits.values():
            if (k.site or "") in SEGMENT_SITES and k.wikitree_id:
                kits_of.setdefault(k.wikitree_id.lower(), []).append(f"{kit_ref(k)} ({k.site})")
        rows_ = [{"match_a": cat.spelling(a), "match_b": cat.spelling(b),
                  "kits_a": ";".join(sorted(kits_of.get(a, []))),
                  "kits_b": ";".join(sorted(kits_of.get(b, []))),
                  "forks": len(at), "at": ";".join(sorted(cat.spelling(w) for w in at))}
                 for (a, b), at in gaps.items()]
        rows_.sort(key=lambda r: (-r["forks"], r["match_a"], r["match_b"]))
        return csv_response(reconstruct.csv_text(reconstruct.GAP_COLUMNS, rows_))

    @app.get("/people/{wikitree_id}/sides", operation_id="chromosomeSides")
    def chromosome_sides(wikitree_id: PrivateId):
        """This tester's chromosomes labelled by which parent each stretch came from."""
        who = find_person(wikitree_id)["wikitree_id"]
        cat = cache.get()
        low = who.lower()
        rows = [r for r in tree.reconstruction_rows()
                if (r["base_kit"] in {kit_ref(k) for k in cat.kits.values()
                                      if (k.wikitree_id or "").lower() == low})]
        spans = reconstruct.side_spans(rows, cat.parents, low)
        if not spans:
            raise Problem(404, "No sides to show",
                          f"Nothing of {who}'s DNA has been put on a copy yet. That needs a "
                          f"tested child of theirs, and matches compared with both of them; "
                          f"run the reconstruction first.")
        by_kit = {kit_ref(k): cat.spelling((k.wikitree_id or "").lower()) or ""
                  for k in cat.kits.values()}
        for s in spans:
            s["reference"] = by_kit.get(s["reference"], s["reference"])
        spelled = {s["side"]: cat.spelling(s["side"].lower()) or s["side"] for s in spans}
        names = {p["wikitree_id"]: p for p in tree.people_details(sorted(set(spelled.values())))}
        for s in spans:
            s["side"] = spelled[s["side"]]
            p = names.get(s["side"], {})
            s["name"] = " ".join(x for x in (p.get("given_names"), p.get("last_name_birth")) if x)
        return csv_response(reconstruct.csv_text(reconstruct.SIDE_COLUMNS, spans))

    def segment_kits(who: str) -> list[int]:
        return [k.kit_id for k in cache.get().kits.values()
                if (k.wikitree_id or "").lower() == who.lower()
                and (k.site or "") in SEGMENT_SITES]

    def named(rows: list[dict], fields: list[str]) -> list[dict]:
        """Spell the WikiTree IDs in these fields and put each one's name beside it
        (`match` -> `name`, `match_a` -> `name_a`)."""
        cat = cache.get()
        for r in rows:
            for f in fields:
                r[f] = cat.spelling((r[f] or "").lower()) or r[f]
        ids = sorted({r[f] for r in rows for f in fields if r[f]})
        people = {p["wikitree_id"]: p for p in tree.people_details(ids)}
        for r in rows:
            for f in fields:
                p = people.get(r[f], {})
                r[f.replace("match", "name") if f.startswith("match") else f"{f}_name"] = \
                    " ".join(x for x in (p.get("given_names"), p.get("last_name_birth")) if x)
        return rows

    @app.get("/people/{wikitree_id}/segment-sides", operation_id="segmentSides")
    def segment_sides(wikitree_id: PrivateId):
        """Which copy of a chromosome each of this tester's shared segments sits on, worked
        out from what their matches share with each other and, more often, do not.

        Two matches over one stretch are on the same copy when they share that stretch with
        each other and on opposite copies when they were compared and share nothing there.
        Chaining those sorts each chromosome's matches into clusters; '3a' and '3b' are the
        two copies one cluster covers. A cluster with a member whose side is already known
        takes that side, and `strength` says whether the chain to it is made of no-match
        statements alone ('firm') or leans on a shared stretch somewhere ('soft'), which
        endogamy can fake. Stored by the last reconstruction run."""
        who = find_person(wikitree_id)["wikitree_id"]
        kits = segment_kits(who)
        rows = tree.segment_sides(kits)
        if not rows:
            raise Problem(404, "Nothing sorted yet",
                          f"No segment of {who}'s has been put on a copy. That needs matches "
                          f"who were compared with each other; run the reconstruction "
                          f"(reconstructAncestors) to work it out.")
        rows = named([r | {"match": r["match_person"], "kit": r["match_kit"]} for r in rows],
                     ["match", "side"])
        return csv_response(reconstruct.csv_text(sides.SEGMENT_COLUMNS, rows))

    @app.get("/people/{wikitree_id}/side-conflicts", operation_id="sideConflicts")
    def side_conflicts(wikitree_id: PrivateId):
        """Statements about this tester's segments that cannot all be true: following them
        round asks one segment to be on both copies at once. One of them is wrong, which
        usually means a segment that is identical by state or two readings merged into one
        row, so they are worth looking at. Stored by the last reconstruction run."""
        who = find_person(wikitree_id)["wikitree_id"]
        rows = tree.side_conflicts(segment_kits(who))
        return csv_response(reconstruct.csv_text(
            sides.CONFLICT_COLUMNS, named([r | {"match_a": r["person_a"],
                                                "match_b": r["person_b"]} for r in rows],
                                          ["match_a", "match_b"])))

    @app.get("/people/{wikitree_id}/side-evidence", operation_id="sideEvidence")
    def side_evidence(wikitree_id: PrivateId,
                      match: Annotated[str | None, Query(pattern=WIKITREE_ID)] = None,
                      chromosomes: Annotated[str | None, Query(min_length=1)] = None,
                      min_cm: Annotated[float, Query(ge=1)] = 7,
                      max_gens: Annotated[int, Query(ge=1, le=15)] = 15,
                      min_overlap: Annotated[float, Query(ge=0)] = 10):
        """Every statement behind this tester's segment sides, so one of them can be checked.

        One row per pair of overlapping segments whose two matches have been compared: what
        their comparison says (same or opposite copy), how long the stretch they have in
        common is, and whether the statement was applied or dropped for contradicting one
        already in. Pairs that were never compared, and overlaps too short for a no-match to
        mean anything, make no statement and are not here.

        This works it out afresh rather than reading what was stored, so it takes as long as
        a reconstruction run; narrow it with match and chromosomes."""
        base = find_person(wikitree_id)["wikitree_id"]
        try:
            chroms = parse_chromosomes(chromosomes)
        except ValueError as e:
            raise Problem(400, "Invalid parameter",
                          f"chromosomes must be 1-22 and X, separated by commas; got {str(e)!r}.")
        _, _, working = reconstruct_for(base, min_cm, max_gens, save=False,
                                        min_overlap=min_overlap)
        cat = cache.get()
        nodes, placed, clusters = working["nodes"], working["placed"], working["clusters"]
        who = (match or "").lower()
        out = []
        for rule in working["rules"]:
            a, b = nodes[rule["a"]], nodes[rule["b"]]
            if chroms is not None and rule["chromosome"] not in chroms:
                continue
            if who and who not in (a["match"], b["match"]):
                continue
            out.append({"chromosome": rule["chromosome"], "start_pos": rule["start_pos"],
                        "end_pos": rule["end_pos"], "overlap_cm": rule["overlap_cm"],
                        "match_a": a["match"], "match_b": b["match"],
                        "says": "same" if rule["says"] == sides.SAME else "opposite",
                        "applied": "yes" if rule["applied"] else "no",
                        "cluster_a": clusters.get(rule["a"], ""),
                        "cluster_b": clusters.get(rule["b"], ""),
                        "a_cm": a["cm"], "b_cm": b["cm"]})
        out.sort(key=lambda r: (r["chromosome"], r["start_pos"], r["match_a"], r["match_b"]))
        return csv_response(reconstruct.csv_text(
            sides.EVIDENCE_COLUMNS, named(out, ["match_a", "match_b"])))

    @app.get("/reconstructions", operation_id="listReconstructions")
    def list_reconstructions():
        return csv_response(reconstruction_summary(tree.reconstruction_rows()))

    @app.get("/people/{wikitree_id}/reconstruction", operation_id="getReconstruction")
    def get_reconstruction(wikitree_id: PrivateId):
        who = find_person(wikitree_id)["wikitree_id"]
        rows = tree.reconstruction_rows(who)
        if not rows:
            raise Problem(404, "No reconstruction",
                          f"Nothing has been assigned to {who} yet. Run reconstructAncestors on "
                          f"a tester who descends from them.")
        return csv_response(reconstruct.csv_text(reconstruct.SEGMENT_COLUMNS, rows))

    # ---- one person -----------------------------------------------------------------------

    @app.get("/people/{wikitree_id}", operation_id="getPerson")
    def get_person(wikitree_id: PrivateId):
        p = find_person(wikitree_id)
        w = p["wikitree_id"]
        mine_kits = [k for k in tree.kits() if k.get("wikitree_id") == w]
        kits = sorted(k["ged_id"] for k in mine_kits if k["ged_id"])
        all_kits = [f"{k['ged_id'] or k['kit_id']} ({k.get('site') or 'site not recorded'})"
                    for k in sorted(mine_kits, key=lambda k: k["kit_id"])]
        tags = mine_kits[0]["tags"] if mine_kits else tree.person_tags(w)
        haplo = list(dict.fromkeys(f"{kind}:{k[col]}" for k in mine_kits
                                   for kind, col in (("Y", "y_haplogroup"), ("mt", "mt_haplogroup"))
                                   if k.get(col)))
        row = dict(p, children=p.get("children") or [], ged_ids=kits, kits=all_kits, haplogroups=haplo, tags=list(tags or []))
        cols = ("wikitree_id", "private", "placeholder", "given_names", "last_name_birth", "suffix",
                "sex", "birth_date", "birth_place", "death_date", "death_place", "is_living",
                "father", "mother", "children", "ged_ids", "kits", "haplogroups", "tags",
                "notes")
        buf = io.StringIO()
        out = csv.writer(buf, lineterminator="\n")
        out.writerow(cols)
        out.writerow([";".join(row[c]) if c in ("children", "ged_ids", "kits", "haplogroups", "tags")
                      else ("yes" if row.get(c) else "no") if c in ("private", "placeholder", "is_living")
                      else "" if row.get(c) is None else row[c] for c in cols])
        return csv_response(buf.getvalue())

    # Added last, so it comes before everything else.
    app.add_middleware(Guard, hosts=THIS_COMPUTER | settings.hosts, secret=settings.secret,
                       refuse=lambda why: problem(403, "Refused", why))
    return app


app = create_app()
