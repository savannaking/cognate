"""Adding and changing kits one at a time, and tagging people.

A kit is one test on one site: GEDmatch, Ancestry, 23andMe, FTDNA or MyHeritage. A test
whose company isn't known gets the likeliest site, with a note saying it is a guess. (A few
kits from before that rule have no site: they keep only notes until they are given one, by
adding the kit again on its site, or deleted.) Every kit has notes,
the place for any name or alias the tester is listed under, and `managed`, true for a test in
your own account on that site, which is what lets a comparison be run from it; each site has
fields of its own
(SITE_FIELDS): a GEDmatch kit its GEDmatch number (required),
an Ancestry kit the tester's Ancestry DNA test ID, an FTDNA kit its FTDNA kit number and the
haplogroups, a 23andMe kit the haplogroups, a MyHeritage kit its MyHeritage DNA kit ID. A kit's site can't be changed; a test that is
also on GEDmatch is a second kit, a GEDmatch one, on the same person.

A kit always belongs to a person: they are entered first (in the WikiTree data, or added to
the private tree, with a made-up ID if need be), and the kit is added to them by WikiTree ID.
The tester's name, sex and tags are the person's, so they are changed on the person, not here.

A kit is named by its GEDmatch number, or by its kit_id when it has none (find_kit).

Every rule is checked here before anything is written; a broken rule is an Invalid whose
detail says what to change.
"""
import csv
import io
import uuid

from .kits import KIT_RE, kit_label
from .private import Invalid, one_kit, resolve_person
from .tree import KIT_FIELDS, KIT_OWN_FIELDS, SITE_FIELDS, SITES, Tree

DETAIL_COLUMNS = ("kit_id", "site", "managed", "ged_id", "first_name", "surname", "suffix", "sex",
                  "wikitree_id", "ancestry_id", "ftdna_kit", "mh_id", "y_haplogroup", "mt_haplogroup", "tags",
                  "notes")
LISTS = ("tags",)


def kit_detail_csv(rows: list[dict]) -> str:
    """Kits with every stored field: lists joined with ';'."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(DETAIL_COLUMNS)
    for r in rows:
        w.writerow([";".join(r.get(c) or []) if c in LISTS
                    else ("yes" if r.get(c) else "") if c == "managed"
                    else "" if r.get(c) is None else r[c] for c in DETAIL_COLUMNS])
    return buf.getvalue()


def site_name(site: str | None) -> str:
    """The site as stored ('' = not given), whatever the case it was given in."""
    s = (site or "").strip()
    if not s:
        return ""
    hit = next((x for x in SITES if x.casefold() == s.casefold()), None)
    if hit is None:
        raise Invalid(400, "Invalid parameter",
                      f"site must be one of {', '.join(SITES)}; got {site!r}.")
    return hit


class KitEditor:
    def __init__(self, tree: Tree):
        self.tree = tree

    def one(self, kit: str) -> dict:
        return one_kit(self.tree.kits(), kit)

    def _check_ged_id(self, ged_id: str, kit_id: int | None) -> str:
        g = ged_id.strip().upper()
        if not KIT_RE.match(g):
            raise Invalid(400, "Invalid parameter",
                          f"{ged_id!r} does not look like a GEDmatch kit number (one or two "
                          f"letters, then digits, like AB1234567).")
        other = next((k for k in self.tree.kits() if k["ged_id"] == g), None)
        if other and other["kit_id"] != kit_id:
            raise Invalid(409, "Kit already exists", f"Kit {g} is already in the system; use updateKit.")
        return g

    def _only_for_site(self, site: str, v: dict[str, str], clear: list[str], label: str) -> None:
        """Every field given or cleared must be one this site keeps."""
        mine = KIT_OWN_FIELDS + SITE_FIELDS[site]
        bad = [f for f in list(v) + clear if f not in mine]
        if bad:
            if not site:
                raise Invalid(400, "Invalid parameter",
                              f"{label} has no site recorded, so it keeps nothing but notes. Find out "
                              f"which company the test was on (or pick the likeliest and say so in its "
                              f"notes), add it again on that site (addKit), and delete this one.")
            where = f"a {site} kit"
            has = ", ".join(SITE_FIELDS[site]) or "nothing but notes"
            raise Invalid(400, "Invalid parameter",
                          f"{label} is {where}, which can't have {', '.join(dict.fromkeys(bad))}: it keeps "
                          f"{has}. A test on another site is a kit of its own on the same person "
                          f"(addKit with that site).")

    def _check(self, v: dict[str, str]) -> None:
        if v.get("ancestry_id"):
            try:
                v["ancestry_id"] = str(uuid.UUID(v["ancestry_id"]))
            except ValueError:
                raise Invalid(400, "Invalid parameter",
                              f"ancestry_id must be a UUID, like 0000abcd-0000-4000-8000-000000000001 "
                              f"(the long ID in an Ancestry match page's URL); got {v['ancestry_id']!r}.")

    def _no_y_on_women(self, who: str, v: dict[str, str], label: str) -> None:
        """A Y haplogroup can't be on a kit of someone recorded as female."""
        if v.get("y_haplogroup") and self.tree.people([who]).get(who, (False, ""))[1] == "F":
            raise Invalid(400, "Invalid parameter",
                          f"{label} belongs to {who}, who is recorded as female, so it cannot have a "
                          f"Y haplogroup. Record it on the kit of the man who tested.")

    def add(self, site: str | None, values: dict[str, str], wikitree_id: str, variants: list[str]) -> dict:
        site = site_name(site)
        if not site and values.get("ged_id"):
            site = "GEDmatch"                          # a GEDmatch number says where the kit is
        if not site:
            raise Invalid(400, "Invalid parameter",
                          f"site is required: {', '.join(SITES)}. If the company isn't known, give "
                          f"the likeliest and say in notes that it is a guess.")
        label = f"The {site} kit" if site else "The kit"
        self._only_for_site(site, values, [], label)
        if site == "GEDmatch":
            if not values.get("ged_id"):
                raise Invalid(400, "Invalid parameter", "A GEDmatch kit needs its ged_id (GEDmatch kit number).")
            values["ged_id"] = self._check_ged_id(values["ged_id"], None)
        who = resolve_person(self.tree, wikitree_id, variants)
        self._check(values)
        self._no_y_on_women(who, values, label)
        kit_id = self.tree.insert_kit(who, site, values)
        return self.one(str(kit_id))

    def update(self, kit: str, values: dict[str, str], clear: list[str], wikitree_id: str | None,
               variants: list[str]) -> dict:
        row = self.one(kit)
        kit_id, site = row["kit_id"], row.get("site") or ""
        if not site:     # dna.kits_site_required refuses any change to such a kit
            raise Invalid(400, "Kit has no site",
                          f"Kit {kit_label(row)} has no site recorded, so it can't be changed, only "
                          f"deleted. Find out which company the test was on (or pick the likeliest "
                          f"and say so in notes), add it again on that site (addKit), and delete "
                          f"this one.")
        if "wikitree_id" in clear:
            raise Invalid(400, "Invalid parameter",
                          "A kit always belongs to a person, so wikitree_id can't be cleared. Give "
                          "the wikitree_id of the person it belongs to instead.")
        if "ged_id" in clear:
            raise Invalid(400, "Invalid parameter",
                          "A GEDmatch kit always has its GEDmatch number, so ged_id can't be cleared.")
        if "managed" in clear:
            raise Invalid(400, "Invalid parameter",
                          "managed is yes or no, never blank: pass managed=false to say the test "
                          "isn't in your own account on that site.")
        unknown = [c for c in clear if c not in KIT_FIELDS]
        if unknown:
            raise Invalid(400, "Invalid parameter",
                          f"clear names fields that are not there: {', '.join(unknown)}. Fields: "
                          f"notes, {', '.join(SITE_FIELDS[site]) or '(nothing else on this kit)'}. The "
                          f"tester's name, sex and tags are the person's (updatePrivatePerson, tagPerson).")
        both = [c for c in clear if values.get(c)]
        if both:
            raise Invalid(400, "Invalid parameter", f"{', '.join(both)} given and also cleared.")
        self._only_for_site(site, values, clear, f"Kit {kit_label(row)}")
        if values.get("ged_id"):
            values["ged_id"] = self._check_ged_id(values["ged_id"], kit_id)
        self._check(values)
        who = resolve_person(self.tree, wikitree_id, variants) if wikitree_id else row["wikitree_id"]
        y = {"y_haplogroup": values.get("y_haplogroup") or
             ("" if "y_haplogroup" in clear else row.get("y_haplogroup") or "")}
        if who:
            self._no_y_on_women(who, y, kit_label(row))
        if values or clear:
            self.tree.update_kit(kit_id, site, values, clear)
        if wikitree_id and who != row["wikitree_id"]:
            self.tree.link_kit(kit_id, who)
        return self.one(str(kit_id))

    def delete(self, kit: str) -> dict:
        """Remove a kit entered by mistake, or one replaced by a kit on the right site. A
        GEDmatch kit is refused: its matches and segments would go with it."""
        row = self.one(kit)
        if row["ged_id"]:
            raise Invalid(409, "GEDmatch kit",
                          f"Kit {row['ged_id']} is a GEDmatch kit; deleting it would delete its stored "
                          f"matches and segments too, so it isn't done here.")
        self.tree.delete_kit(row["kit_id"])
        return row

    def tag_person(self, wikitree_id: str, variants: list[str], add: list[str], remove: list[str]) -> tuple[str, list[str]]:
        """Add and take off tags on a person; their WikiTree ID and the tags they end with."""
        who = resolve_person(self.tree, wikitree_id, variants)
        self.tree.add_person_tags(who, add)
        self.tree.remove_person_tags(who, remove)
        return who, self.tree.person_tags(who)
