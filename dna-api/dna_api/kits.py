"""Kits as read from dna.kit_list (one per test, on one site), and helpers for reading kit numbers
and WikiTree IDs."""
import re
from dataclasses import dataclass, field

# A GEDmatch kit number: one or two letters then digits (A100001, B200002, EX7000007).
KIT_RE = re.compile(r"^[A-Za-z]{1,2}[0-9]{4,}$")

# The placeholder for a tester not yet placed in the tree: UNPLACED-<kit number>.
UNPLACED_PREFIX = "unplaced-"


def tree_id(value: str | None) -> str | None:
    """A WikiTree ID, or None for a blank or UNPLACED-... placeholder."""
    v = (value or "").strip()
    return None if not v or v.lower().startswith(UNPLACED_PREFIX) else v


def split_list(s: str | None) -> list[str]:
    return [x.strip() for x in (s or "").split(";") if x.strip()]


def find_kit(kits: list[dict], kit: str) -> dict | None:
    """A kit by its GEDmatch number (any case) or, for a kit that isn't a GEDmatch kit, its
    kit_id (all digits; no GEDmatch number is)."""
    k = kit.strip()
    if k.isdigit():
        return next((r for r in kits if r["kit_id"] == int(k)), None)
    return next((r for r in kits if r["ged_id"] == k.upper()), None)


def kit_label(r: dict) -> str:
    """How a kit is named to the user: its GEDmatch number, or `kit <kit_id>` without one."""
    return r.get("ged_id") or f"kit {r['kit_id']}"


# The sites whose comparisons are stored (dna.matches): their downloads (or, for 23andMe, its
# saved comparison page) give segments.
SEGMENT_SITES = ("GEDmatch", "MyHeritage", "23andMe")


def kit_ref(k) -> str:
    """How a kit is named everywhere a kit is asked for, and how stored comparisons name it
    (dna.kit_ref): its GEDmatch number, or its kit_id for a kit on any other site."""
    ged = k.get("ged_id") if isinstance(k, dict) else k.ged_id
    kit_id = k["kit_id"] if isinstance(k, dict) else k.kit_id
    return ged or str(kit_id)


@dataclass
class KitRecord:
    kit_id: int
    ged_id: str | None                   # upper case; None unless a GEDmatch kit
    wikitree_id: str | None = None       # the person the kit belongs to
    first_name: str | None = None        # the person's given names
    surname: str | None = None           # the person's surname at birth
    tags: list[str] = field(default_factory=list)    # the person's
    site: str | None = None              # GEDmatch, Ancestry, 23andMe, FTDNA, MyHeritage; None = not recorded
    y_haplogroup: str | None = None
    mt_haplogroup: str | None = None
    managed: bool = False                # a test in your own account on that site, so you can run
                                         # a comparison from it (the "mine" side of a download)
    suffix: str | None = None            # the person's name suffix (Jr, Sr, III)

    @classmethod
    def from_row(cls, r: dict) -> "KitRecord":
        return cls(r["kit_id"], r.get("ged_id"), r.get("wikitree_id"), r.get("first_name"), r.get("surname"),
                   list(r.get("tags") or []), r.get("site"), r.get("y_haplogroup"), r.get("mt_haplogroup"),
                   bool(r.get("managed")), r.get("suffix"))


def person_name(k) -> str:
    """A kit's person's name as it is shown: given names, surname and suffix (Sam Example Jr).
    Takes a kit row (dict) or a KitRecord."""
    get = k.get if isinstance(k, dict) else (lambda f: getattr(k, f, None))
    name = " ".join(x for x in (get("first_name"), get("surname")) if x)
    suffix = (get("suffix") or "").strip()
    if not suffix or name.casefold() == suffix.casefold() or name.casefold().endswith(" " + suffix.casefold()):
        return name             # no suffix, or the name already ends with it
    return f"{name} {suffix}".strip()


def testers(kits: list[KitRecord]) -> list[list[KitRecord]]:
    """The kits grouped by tester: kits of the same person are one tester (one tested twice,
    or uploaded twice). Each group is in kit_id order; groups come in the order of their
    first kit."""
    sets: dict = {}
    for k in sorted(kits, key=lambda k: k.kit_id):
        sets.setdefault(k.wikitree_id.lower() if k.wikitree_id else k.kit_id, []).append(k)
    return list(sets.values())
