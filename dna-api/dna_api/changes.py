"""Which requests are changes that can be undone, and what to call them.

tree-app sends X-Change-Id (a UUID) and X-Change-Label with each request of one thing somebody
did, so that however many requests it takes, it is one change to undo. A request without them is
a change of its own, named after what it does. Recording and undoing are done in the database
(db/changes/0001_schema.sql).
"""
import re
import uuid
from urllib.parse import unquote

ID_HEADER, LABEL_HEADER = "x-change-id", "x-change-label"
MAX_LABEL = 200

# Only these are recorded. Not here: segment imports, reconstructions, and fetching from WikiTree.
CHANGES = [(method, re.compile(path), label) for method, path, label in (
    ("POST", r"/tree-private", "Added a person"),
    ("PATCH", r"/tree-private/([^/]+)", "Edited {}"),
    ("DELETE", r"/tree-private/([^/]+)", "Deleted {}"),
    ("POST", r"/tree-private/([^/]+)/rename", "Changed the ID of {}"),
    ("POST", r"/merge", "Merged two profiles"),
    ("PUT", r"/tree-overrides/([^/]+)", "Changed the parents of {}"),
    ("DELETE", r"/tree-overrides/([^/]+)", "Changed the parents of {}"),
    ("POST", r"/kits", "Added a DNA test"),
    ("PATCH", r"/kits/([^/]+)", "Edited DNA test {}"),
    ("DELETE", r"/kits/([^/]+)", "Deleted DNA test {}"),
    ("PATCH", r"/people/([^/]+)/tags", "Changed the tags of {}"),
    ("PUT", r"/people/([^/]+)/notes", "Changed the notes on {}"),
    ("DELETE", r"/people/([^/]+)/notes", "Changed the notes on {}"),
)]


def change_of(method: str, path: str, headers) -> tuple[str, str] | None:
    """The change this request is (part of), as (id, label); None if it isn't one to undo.
    `path` is decoded; the label header is percent-encoded."""
    for m, pattern, label in CHANGES:
        found = pattern.fullmatch(path) if m == method else None
        if found:
            break
    else:
        return None
    try:
        change_id = str(uuid.UUID(headers.get(ID_HEADER) or ""))
    except ValueError:
        change_id = str(uuid.uuid4())
    given = " ".join(unquote(headers.get(LABEL_HEADER) or "").replace("\0", "").split())
    return change_id, (given or label.format(*found.groups()))[:MAX_LABEL]
