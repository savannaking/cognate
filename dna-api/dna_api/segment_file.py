"""Import a segment download into dna.matches / dna.segments.

Two formats are read, told apart by their header row:

**GEDmatch** Multiple Kit Analysis (csvsegmatch_.csv), one row per shared segment:

    PrimaryKit, MatchedKit, chr, Start, End, Segment cM, SNPs, MatchedName, Matched Sex, MatchedEmail

Multiple Kit Analysis compares the first kit in its list against every other kit in it, so
the download only lists the pairs that share something. The kit list entered on GEDmatch
(the kit line from planComparisons) says which pairs were compared:
  - first kit - a kit with segments in the file: its segments are stored; the database sets
    total_cm to their merged autosomal total (dna.matches_total trigger)
  - first kit - any other listed kit: recorded as compared and sharing nothing (total_cm = 0),
    unless the pair already has segments or a matrix total, which are left as they are
  - pairs not involving the first kit were not compared by this run and are not touched

**MyHeritage**, the "Shared DNA segments of A and B" download from one match page:

    Name, Match Name, Chromosome, Start Location, End Location, Start RSID, End RSID, Centimorgans, SNPs

It is one pair only, and it lists the segments the two share and nothing else, so it says
nothing about pairs sharing nothing. The two kits can be left out: the file's two names are
looked up among the MyHeritage kits (a kit's person's name, or a name in its notes), and the
first name has to be one of your own tests (`managed`), since the download comes off one of your
own match pages. When the kits are given instead (yours first), each file name is checked
against the kit it was given for and a name that doesn't look like that kit's tester stops the
import. The RSIDs are stored with the segment.

**23andMe** has no download. Its DNA Relatives comparison page (you and up to three relatives,
"Now comparing DNA segments") carries a "Detailed segment data" table, so the page saved from the
browser (.mhtml, or .html) is read instead (read_upload turns that table into rows):

    Comparison, Chrom., Start Position, End Position, Genetic Distance (cM), Number of SNPs, Identity

The Comparison column is "A / B", A being your own profile, so one page can hold up to three pairs.
The kits are found from the names as a MyHeritage file's are: A has to be one of your own 23andMe
tests (`managed`), and each B a 23andMe kit whose person or notes carry that name. Kits given
instead are yours first, then the relatives in the page's order. Only half-identical rows are
stored: a "Full" row (completely identical, as between full siblings) lies inside a half-identical
segment of the same pair, so storing it too would add nothing the merge doesn't drop, and there
is no column to mark it; the summary counts them. Like a MyHeritage file, the page lists only who
shares something, so it records no "no match". 23andMe positions are GRCh37, like the others.

Columns are found by their header, in any order (B37 Start Pos'n, Centimorgans (cM) and the
like work too). Names and e-mail addresses are never stored; a MyHeritage file's names are
only used to check the kits given.

Kits are named as the rest of the API names them: a GEDmatch kit by its GEDmatch number, any
other kit by its kit_id. Both kits of a comparison must be on the same site, since the sites
measure cM on different genetic maps and a pair on both sites is two separate readings.

All or nothing: every kit must be in the database, every GEDmatch row's PrimaryKit must be
the first kit and every MatchedKit must be on the list; otherwise nothing is written.
Segments already stored are skipped, so importing the same file twice is harmless.
"""
import csv
import email
import io
import json
import re
import secrets
from dataclasses import dataclass, field
from datetime import date
from email import policy
from html.parser import HTMLParser

from .kits import KIT_RE, person_name

CHROMS = {str(i): i for i in range(1, 23)} | {"X": 23, "23": 23}
SEGMENT_SITES = ("GEDmatch", "MyHeritage", "23andMe")   # the sites whose downloads this reads
ONE_PAIR_SITES = ("MyHeritage", "23andMe")    # files naming the people, not a kit list
TTAM_HEAD = ["Comparison", "Chrom.", "Start Position", "End Position", "Genetic Distance (cM)",
             "Number of SNPs", "Identity"]


class SegmentFileError(Exception):
    """Something to fix before anything is written; the message says what."""


def _field(header: str) -> str | None:
    k = re.sub(r"[^a-z0-9]", "", (header or "").lower())
    if k in ("primarykit", "gedid1", "kit1"):
        return "kit1"
    if k in ("matchedkit", "matchkit", "gedid2", "kit2"):
        return "kit2"
    if k == "name":                              # MyHeritage: the two testers' names
        return "name1"
    if k == "comparison":                        # 23andMe: "A / B"
        return "pair"
    if k == "identity":                          # 23andMe: Half or Full
        return "identity"
    if k in ("matchname", "matchedname2"):
        return "name2"
    if k in ("chr", "chrom", "chromosome"):
        return "chr"
    if k in ("startrsid", "rsidstart"):
        return "start_rsid"
    if k in ("endrsid", "rsidend"):
        return "end_rsid"
    if re.match(r"^(b3[67])?start", k):
        return "start"
    if re.match(r"^(b3[67])?end", k):
        return "end"
    if k in ("cm", "segmentcm", "centimorgans", "centimorganscm", "sharedcm",
             "geneticdistancecm", "geneticdistance"):
        return "cm"
    if k.startswith("snp") or k in ("numberofsnps", "numsnps"):
        return "snps"
    return None


def file_site(values: list[list[str]]) -> str:
    """Which site's download this is, from its header row: GEDmatch names the kits, a
    MyHeritage one names the two people."""
    head = [_field(h) for h in (values[0] if values else [])]
    if "kit1" in head:
        return "GEDmatch"
    if "name1" in head and "name2" in head:
        return "MyHeritage"
    if "pair" in head:
        return "23andMe"
    return ""


@dataclass
class Pair:
    a: str                                       # the two kits, a < b as stored
    b: str
    segs: set = field(default_factory=set)       # (chromosome, start, end, cM, SNPs|None, rsids)


def _num(s: str, kind=float):
    return kind(float(s.replace(",", "").strip()))


def kit_list(kits, site: str = "GEDmatch", may_be_empty: bool = False) -> list[str]:
    """The compared kits, in the file's order, from a list or a comma/space-separated line
    (a leading 'kits (27):' from planComparisons is ignored). A GEDmatch run's kits are
    GEDmatch numbers; a MyHeritage file is one pair, yours first."""
    if isinstance(kits, str):
        kits = re.split(r"[\s,;]+", re.sub(r"^\s*kits\s*\(\d+\)\s*:", "", kits, flags=re.I))
    out = []
    for k in (str(x).strip().upper() for x in kits or []):
        if k and k not in out:
            out.append(k)
    bad = [k for k in out if not (KIT_RE.match(k) or k.isdigit())]
    if bad:
        raise SegmentFileError(f"Not kits: {', '.join(bad)}. A kit is a GEDmatch number, or the "
                               f"kit_id of a kit on another site (searchKits lists them).")
    if site == "23andMe":
        if not out and may_be_empty:
            return []                 # resolved from the page's names instead
        if len(out) < 2:
            raise SegmentFileError("A 23andMe page is your test against up to three relatives: give "
                                   "your kit first, then theirs in the page's order (kit_ids).")
        return out
    if site == "MyHeritage":
        if not out and may_be_empty:
            return []                 # resolved from the file's names instead
        if len(out) != 2:
            raise SegmentFileError("A MyHeritage file is one pair: give exactly two kits, yours "
                                   "first (their kit_id, or a GEDmatch number for a GEDmatch kit).")
        return out
    if len(out) < 2:
        raise SegmentFileError("Give at least two kits: the kit list entered on GEDmatch, "
                               "first kit first.")
    return out


def _cells(head: list[str | None], cells: list[str]) -> dict:
    out: dict = {}
    for i, f in enumerate(head):
        if f and f not in out:
            out[f] = (cells[i] if i < len(cells) else "").strip()
    return out


def _segment(cell: dict, n: int, errors: list) -> tuple | None:
    """One row's segment, or None with the problem recorded."""
    c = CHROMS.get(re.sub(r"^CHR", "", cell["chr"].upper()))
    if c is None:
        errors.append(f"row {n}: chr {cell['chr']!r} should be 1-22 or X")
        return None
    try:
        start, end = _num(cell["start"], int), _num(cell["end"], int)
        cm = _num(cell["cm"])
        snps = _num(cell["snps"], int) if cell.get("snps") else None
    except ValueError:
        errors.append(f"row {n}: Start, End and cM must be numbers (SNPs a number or blank)")
        return None
    if cm <= 0:
        errors.append(f"row {n}: the segment's cM should be more than 0")
        return None
    return (c, min(start, end), max(start, end), cm, snps,
            cell.get("start_rsid") or None, cell.get("end_rsid") or None)


def parse(values: list[list[str]], kits: list[str]) -> tuple[list[Pair], list[str]]:
    """Every pair a GEDmatch run compared (first kit against each other kit), with the file's
    segments, and a list of problems. `values` is the file's rows, header first."""
    first, others = kits[0], set(kits[1:])
    if not values:
        return [], ["the file is empty (a segment download has at least a header row)"]
    head = [_field(h) for h in values[0]]
    missing = [n for f, n in (("kit1", "PrimaryKit"), ("kit2", "MatchedKit"), ("chr", "chr"),
                              ("start", "Start"), ("end", "End"), ("cm", "Segment cM"))
               if f not in head]
    if missing:
        return [], [f"the header row ({', '.join(values[0])}) has no column for "
                    f"{', '.join(missing)}; is this a GEDmatch segment download?"]
    pairs = {tuple(sorted((first, k))): Pair(*sorted((first, k))) for k in kits[1:]}
    errors: list[str] = []
    for n, cells in enumerate(values[1:], start=2):
        cell = _cells(head, cells)
        if not any(cell.values()):
            continue                                 # blank row
        k1, k2 = cell["kit1"].upper(), cell["kit2"].upper()
        if k1 != first:
            errors.append(f"row {n}: PrimaryKit {k1 or '(blank)'} is not the first kit in the "
                          f"list ({first}); give the kits in the order entered on GEDmatch")
            continue
        if k2 not in others:
            errors.append(f"row {n}: MatchedKit {k2 or '(blank)'} is not in the kit list; "
                          f"is the list the one this file came from?")
            continue
        seg = _segment(cell, n, errors)
        if seg:
            pairs[tuple(sorted((k1, k2)))].segs.add(seg)
    return list(pairs.values()), errors


def myheritage_rows(values: list[list[str]]) -> tuple[set, list[str], list[str]]:
    """A MyHeritage download's segments, the two names it is about (in the file's own order)
    and the problems. The kits are not needed to read it."""
    if not values:
        return set(), [], ["the file is empty (a segment download has at least a header row)"]
    head = [_field(h) for h in values[0]]
    missing = [n for f, n in (("name1", "Name"), ("name2", "Match Name"), ("chr", "Chromosome"),
                              ("start", "Start Location"), ("end", "End Location"),
                              ("cm", "Centimorgans")) if f not in head]
    if missing:
        return set(), [], [f"the header row ({', '.join(values[0])}) has no column for "
                           f"{', '.join(missing)}; is this a MyHeritage segment download?"]
    segs: set = set()
    errors: list[str] = []
    names: list[str] = []
    for n, cells in enumerate(values[1:], start=2):
        cell = _cells(head, cells)
        if not any(cell.values()):
            continue
        here = [cell["name1"], cell["name2"]]
        if not names:
            names = here
        elif here != names:
            errors.append(f"row {n}: this row is {here[0]!r} and {here[1]!r}, but the file "
                          f"started with {names[0]!r} and {names[1]!r}; one file is one pair")
            continue
        seg = _segment(cell, n, errors)
        if seg:
            segs.add(seg)
    if not names:
        errors.append("the file has no segment rows")
    if not segs and not errors:
        errors.append("no segments were read from the file")
    return segs, names, errors


def ttam_rows(values: list[list[str]]) -> tuple[dict, int, list[str]]:
    """A 23andMe page's pairs, as {(your name, their name): segments} in the page's order, how
    many completely identical ("Full") rows were left out, and the problems."""
    if not values:
        return {}, 0, ["the page has no segment rows"]
    head = [_field(h) for h in values[0]]
    missing = [n for f, n in (("pair", "Comparison"), ("chr", "Chrom."), ("start", "Start Position"),
                              ("end", "End Position"), ("cm", "Genetic Distance (cM)"))
               if f not in head]
    if missing:
        return {}, 0, [f"the segment table ({', '.join(values[0])}) has no column for "
                       f"{', '.join(missing)}; has 23andMe changed the page?"]
    pairs: dict[tuple[str, str], set] = {}
    full = 0
    errors: list[str] = []
    for n, cells in enumerate(values[1:], start=2):
        cell = _cells(head, cells)
        if not any(cell.values()):
            continue
        who = [" ".join(x.split()) for x in cell["pair"].split(" / ", 1)]
        if len(who) != 2 or not all(who):
            errors.append(f"row {n}: Comparison {cell['pair']!r} should be two names, 'A / B'")
            continue
        if (cell.get("identity") or "half").strip().casefold().startswith("full"):
            full += 1
            continue
        seg = _segment(cell, n, errors)
        if seg:
            pairs.setdefault((who[0], who[1]), set()).add(seg)
    mine = {a for a, _ in pairs}
    if len(mine) > 1:
        errors.append(f"the page compares from more than one profile ({', '.join(sorted(mine))}); "
                      f"a comparison page is one profile against its relatives")
    if not pairs and not errors:
        errors.append("no half-identical segments were read from the page")
    return pairs, full, errors


def parse_myheritage(values: list[list[str]], kits: list[str]) -> tuple[list[Pair], list[str], list[str]]:
    """The one pair a MyHeritage download is about, its segments, the problems, and the two
    names the file gives (in the order the kits were given)."""
    segs, names, errors = myheritage_rows(values)
    pair = Pair(*sorted(kits))
    pair.segs.update(segs)
    return [pair], errors, names


def _key(seg) -> tuple:
    c, s, e, cm, *_ = seg
    return int(c), int(s), int(e), round(float(cm), 4)


def changes(pairs: list[Pair], stored: dict[tuple, dict]) -> list[dict]:
    """What the import does to each pair. `stored` is tree.match_segments(...)."""
    out = []
    for p in pairs:
        old = stored.get((p.a, p.b))
        have = {_key(s) for s in old["segs"]} if old else set()
        rec = {"pair": f"{p.a} - {p.b}"}
        if p.segs:
            new = sum(1 for s in p.segs if _key(s) not in have)
            rec |= {"segments": len(p.segs), "new": new,
                    "total_cm": round(sum(s[3] for s in p.segs if s[0] != 23), 2),
                    "action": "segments added" if new else "already stored"}
        elif old and have:
            rec["action"] = "no segments in this file, but segments are already stored; left as is"
        elif old and old["total_cm"]:
            rec["action"] = "no segments in this file, but a matrix total is stored; left as is"
        elif old:
            rec["action"] = "no match already recorded"
        else:
            rec["action"] = "no match recorded"
        out.append(rec)
    order = {"segments added": 0, "already stored": 1}
    return sorted(out, key=lambda r: (order.get(r["action"], 2), -r.get("total_cm", 0), r["pair"]))


def insert_sql(pairs: list[Pair], kit_ids: dict[str, int]) -> str:
    """One script that stores the pairs and their segments. Kits are written by kit_id, so a
    pair on any site that stores segments works the same way."""
    q = f"$s_{secrets.token_hex(8)}$"           # dollar quote no data can contain
    def ids(p):
        return sorted((kit_ids[p.a], kit_ids[p.b]))
    matches = [dict(zip(("a", "b"), ids(p))) for p in pairs]
    segs = [{"a": ids(p)[0], "b": ids(p)[1], "c": c, "s": s, "e": e, "cm": cm, "n": n,
             "sr": sr, "er": er}
            for p in pairs for c, s, e, cm, n, sr, er in sorted(p.segs, key=_key)]
    return f"""
CREATE TEMP TABLE in_m ON COMMIT DROP AS
  SELECT * FROM jsonb_to_recordset({q}{json.dumps(matches)}{q}::jsonb)
    AS t(a integer, b integer);
CREATE TEMP TABLE in_s ON COMMIT DROP AS
  SELECT * FROM jsonb_to_recordset({q}{json.dumps(segs)}{q}::jsonb)
    AS t(a integer, b integer, c smallint, s integer, e integer, cm numeric, n integer,
         sr text, er text);
-- a new pair starts at total 0 (nothing shared); its segments, if any, then set the total
-- (dna.matches_total trigger). A stored pair keeps what it has until segments arrive.
INSERT INTO dna.matches (kit_id_1, kit_id_2)
  SELECT a, b FROM in_m
  ON CONFLICT (kit_id_1, kit_id_2) DO NOTHING;
INSERT INTO dna.segments (match_id, chromosome, start_pos, end_pos, cm, snps, start_rsid, end_rsid)
  SELECT m.match_id, i.c, i.s, i.e, i.cm, i.n, i.sr, i.er FROM in_s i
  JOIN dna.matches m ON m.kit_id_1 = i.a AND m.kit_id_2 = i.b
  WHERE NOT EXISTS (SELECT 1 FROM dna.segments x WHERE x.match_id = m.match_id
                    AND x.chromosome = i.c AND x.start_pos = i.s AND x.end_pos = i.e
                    AND x.cm = i.cm);
"""


def read_csv(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text.lstrip("﻿"))))


class _Tables(HTMLParser):
    """The rows of every 23andMe segment table on a page (class compare-table), header first.
    The page splits the table into one <table> per relative; only the first has a header."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self.head: list[str] = []
        self._in = 0                              # depth inside a compare-table
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._th = False

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            cls = dict(attrs).get("class") or ""
            if self._in or "compare-table" in cls.split():
                self._in += 1
        elif self._in and tag == "tr":
            self._row = []
        elif self._in and tag in ("td", "th") and self._row is not None:
            self._cell, self._th = [], tag == "th"

    def handle_endtag(self, tag):
        if tag == "table" and self._in:
            self._in -= 1
        elif tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._th and not self.head:
                self.head = self._row
            elif not self._th and any(self._row):
                self.rows.append(self._row)
            self._row, self._th = None, False

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def is_page(text: str) -> bool:
    """Whether an upload is a saved web page (.mhtml or .html) rather than a CSV download."""
    start = text.lstrip("\ufeff \r\n\t")[:4000].lower()
    return (start.startswith(("from:", "mime-version:")) and "multipart/related" in start) \
        or start.startswith(("<!doctype html", "<html")) or "<html" in start[:400]


def page_html(text: str) -> str:
    """The page's own HTML: a saved .mhtml's first text/html part (decoded), or the text itself."""
    start = text.lstrip("\ufeff \r\n\t")[:4000].lower()
    if "multipart/related" not in start:
        return text
    msg = email.message_from_string(text.lstrip("\ufeff"), policy=policy.default)
    for part in msg.walk():
        if part.get_content_type() == "text/html":
            return part.get_content()
    raise SegmentFileError("The saved page has no HTML in it; save it again from the browser "
                           "(Save page as, Webpage, single file or complete).")


def page_rows(text: str) -> list[list[str]]:
    """A saved 23andMe comparison page's "Detailed segment data" table as rows, header first,
    so it is read like a CSV download. Raises SegmentFileError when the page has no such table."""
    t = _Tables()
    t.feed(page_html(text))
    t.close()
    if not t.rows:
        raise SegmentFileError(
            "Nothing was written. This page has no 23andMe segment table (Detailed segment data). "
            "Save the DNA Relatives comparison page itself, with the relatives chosen and the "
            "chromosomes showing, rather than a match's profile or the list.")
    head = t.head if len(t.head) == len(TTAM_HEAD) else TTAM_HEAD
    return [head, *t.rows]


def read_upload(text: str) -> list[list[str]]:
    """An upload's rows, header first: a CSV download as it is, or a saved 23andMe comparison
    page (.mhtml or .html) turned into the rows of its segment table."""
    return page_rows(text) if is_page(text) else read_csv(text)


def _ref(k: dict) -> str:
    return k["ged_id"] or str(k["kit_id"])


def _looks_like(name: str, kit: dict) -> bool:
    """Whether a name from a MyHeritage file looks like this kit's tester: it matches the
    person's name, with or without their suffix (Robert Example, Robert Example Jr), or it turns up in
    the kit's notes (where the names a tester is listed under are kept)."""
    n = " ".join((name or "").split()).casefold()
    if not n:
        return False
    plain = " ".join(x for x in (kit.get("first_name"), kit.get("surname")) if x).casefold()
    for person in {plain, person_name(kit).casefold()}:
        if person and (n == person or n in person or person in n):
            return True
    return n in " ".join((kit.get("notes") or "").split()).casefold()


def _named(name: str, rows: list[dict], site: str, managed: bool | None = None) -> list[dict]:
    """The kits on `site` whose tester this name looks like, newest first (a kit added later
    is the one with the MyHeritage ID on it)."""
    out = [k for k in rows if (k.get("site") or "") == site and _looks_like(name, k)
           and (managed is None or bool(k.get("managed")) == managed)]
    return sorted(out, key=lambda k: -k["kit_id"])


def _mine_list(rows: list[dict], site: str) -> str:
    mine = sorted((k for k in rows if (k.get("site") or "") == site and k.get("managed")),
                  key=lambda k: k["kit_id"])
    return ", ".join(f"{_ref(k)} ({person_name(k) or 'no name recorded'})"
                     for k in mine) or "(none marked yet: updateKit with managed=true)"


def resolve_myheritage(names: list[str], rows: list[dict],
                       given: tuple[str | None, str | None] = (None, None),
                       site: str = "MyHeritage") -> tuple[list[str], list[str]]:
    """The two kits a MyHeritage file (or one pair of a 23andMe page, with `site`) is about,
    worked out from the names in it, and the problems. The first name must be one of your own
    tests on the site (managed), since the download comes off one of your own match pages; the
    second must be exactly one kit.

    `given` is a kit for either side (yours, the match) already known, as when the upload page
    is opened from a kit: it is used when the file's name for that side finds no kit or more
    than one; a name that finds exactly one other kit stops the import, since the file is then
    probably not that kit's download."""
    kits: list[str] = []
    errors: list[str] = []
    for i, name in enumerate(names):
        hits = _named(name, rows, site, managed=True if i == 0 else None)
        want = given[i] if i < len(given) else None
        if want:
            refs = [_ref(k) for k in hits]
            if len(refs) == 1 and refs[0] != want:
                errors.append(f"the file names {name!r}, which is kit {refs[0]}, not kit {want}; "
                              f"check that this is the right file.")
            else:
                kits.append(want)
            continue
        if not hits:
            if i == 0:
                errors.append(f"the file is {name!r}'s download, and none of your {site} tests "
                              f"is under that name. Yours: {_mine_list(rows, site)}. Add the name to the "
                              f"right kit's notes (updateKit), or give the kits yourself.")
            else:
                errors.append(f"no {site} kit looks like {name!r}. Add one for them (addKit "
                              f"with site={site}, the name in its notes), or give the kits "
                              f"yourself.")
            continue
        if len(hits) > 1:
            errors.append(f"{name!r} could be more than one {site} kit "
                          f"({', '.join(_ref(k) for k in hits)}); give the kits yourself, the "
                          f"file's first name first.")
            continue
        kits.append(_ref(hits[0]))
    if len(kits) == 2 and kits[0] == kits[1]:
        errors.append(f"both names come out as kit {kits[0]}; give the kits yourself.")
    return (kits if len(kits) == 2 and not errors else []), errors


def import_rows(values: list[list[str]], kits, tree, dry_run: bool = False,
                refused: str = "Nothing was written.", mine: str | None = None,
                match: str | None = None) -> dict:
    """Store the rows' segments, and a GEDmatch run's no-matches. `values` is the file's rows,
    header first (read_upload). `mine` and `match` are a MyHeritage file's kits when already
    known, used where the file's names don't find them (resolve_myheritage); `mine` works the
    same for a 23andMe page, and `match` too when the page has only one relative; a GEDmatch
    file ignores them. Raises SegmentFileError on any problem before anything is written. The
    result has `site`, `first_kit`, `kits` and `names` (a one-pair file's or a 23andMe page's,
    yours first), `pairs` (what happened to each), `summary` and `message`."""
    site = file_site(values)
    if not site:
        raise SegmentFileError(
            f"{refused} The header row "
            f"({', '.join(values[0]) if values else 'the file is empty'}) is neither a GEDmatch "
            f"download (PrimaryKit, MatchedKit, chr, ...), a MyHeritage one "
            f"(Name, Match Name, Chromosome, ...) nor a saved 23andMe comparison page.")
    kits = kit_list(kits, site, may_be_empty=site in ONE_PAIR_SITES)
    rows = tree.kits()
    known = {_ref(r): r for r in rows}
    errors: list[str] = []
    names: list[str] = []
    given = bool(kits)
    full = 0
    if site == "23andMe":
        found_pairs, full, errors = ttam_rows(values)
        if found_pairs and not errors:
            names = [next(iter(found_pairs))[0], *(b for _, b in found_pairs)]
            if kits and len(kits) != len(names):
                errors.append(f"the page compares {names[0]} with {len(names) - 1} relative(s) "
                              f"({', '.join(names[1:])}), so give {len(names)} kits, yours first; "
                              f"got {len(kits)}")
            elif not kits:                            # work the kits out from the page's names
                hint_mine = (mine or "").strip().upper() or None
                hint_match = (match or "").strip().upper() or None if len(names) == 2 else None
                kits = []
                for i, other in enumerate(names[1:]):
                    got, why = resolve_myheritage([names[0], other], rows,
                                                  (hint_mine, hint_match), site=site)
                    errors += [w for w in why if w not in errors]
                    if got:
                        if not kits:
                            kits.append(got[0])
                        kits.append(got[1])
                if errors:
                    kits = []
                elif len(set(kits)) != len(kits):
                    errors.append(f"two of the page's names come out as the same kit "
                                  f"({', '.join(kits)}); give the kits yourself, yours first.")
                    kits = []
        if not kits:
            raise SegmentFileError(f"{refused} Fix these first:\n- " + "\n- ".join(
                errors or ["the page has no names to find the kits by; give the kits yourself."]))
        pairs = []
        for k, segs in zip(kits[1:], found_pairs.values()):
            pairs.append(Pair(*sorted((kits[0], k))))
            pairs[-1].segs.update(segs)
    elif site == "MyHeritage":
        segs, names, errors = myheritage_rows(values)
        if not kits and names and not errors:        # work the kits out from the file's names
            hint = tuple((x or "").strip().upper() or None for x in (mine, match))
            kits, found = resolve_myheritage(names, rows, hint)
            errors += found
        if not kits:
            raise SegmentFileError(f"{refused} Fix these first:\n- " + "\n- ".join(
                errors or ["the file has no names to find the kits by; give the kits yourself."]))
        pairs = [Pair(*sorted(kits))]
        pairs[0].segs.update(segs)
    else:
        pairs, errors = parse(values, kits)
    unknown = [k for k in kits if k not in known]
    if unknown:
        errors.insert(0, f"not in the database yet (add them with addKit first): "
                         f"{', '.join(unknown)}")
    else:
        wrong_site = [f"{k} is a {known[k]['site'] or 'no site recorded'} kit" for k in kits
                      if (known[k]["site"] or "") != site]
        if wrong_site:
            errors.insert(0, f"this is a {site} file, so "
                             f"{'both kits' if site != '23andMe' else 'every kit'} must be "
                             f"{site} kits: {'; '.join(wrong_site)}")
        elif site in ONE_PAIR_SITES and names and given:
            for ref, name in zip(kits, names):
                if not _looks_like(name, known[ref]):
                    errors.append(
                        f"the file calls this pair {name!r}, but kit {ref} is "
                        f"{person_name(known[ref]) or 'nobody named'}"
                        f" and its notes don't mention that name; give the kits in the file's "
                        f"order (yours first), or put the name in the kit's notes")
    if errors:
        raise SegmentFileError(f"{refused} Fix these first:\n- " + "\n- ".join(errors))
    result = {"site": site, "first_kit": kits[0], "kits": kits, "names": names,
              "pairs": changes(pairs, tree.match_segments([(x.a, x.b) for x in pairs]))}
    with_segs = [x for x in pairs if x.segs]
    summary = (f"{sum(len(x.segs) for x in with_segs)} {site} segment(s) for "
               f"{len(with_segs)} pair(s)")
    if site == "GEDmatch":
        summary += f", {len(pairs) - len(with_segs)} pair(s) with no match"
    if full:
        summary += (f" ({full} completely identical row(s) left out: each lies inside a "
                    f"half-identical segment already counted)")
    if dry_run:
        return result | {"dry_run": True, "summary": summary,
                         "message": f"Dry run: would store {summary}. Nothing written."}
    tree.script(insert_sql(pairs, {k: known[k]["kit_id"] for k in kits}))
    return result | {"summary": summary,
                     "message": f"Saved {summary}."}


def record_no_match(mine: str, match: str, tree, dry_run: bool = False,
                    refused: str = "Nothing was written.") -> dict:
    """Record that a MyHeritage pair was looked at and shares nothing: the match page had no
    shared segments to download, so there is no file. `mine` is your own test (managed) the
    match page is on, `match` the other kit. The pair is stored as compared with a total of 0,
    which is what a GEDmatch run's missing pair gets, so it stops being a download still to
    do; the database dates it (dna.matches.created_at). A pair that already has segments is
    refused: the page can't have had nothing on it. Raises SegmentFileError before anything
    is written. The result has the shape import_rows gives."""
    site = "MyHeritage"
    want = [(x or "").strip().upper() for x in (mine, match)]
    errors: list[str] = []
    if not all(want):
        raise SegmentFileError(f"{refused} Give both kits: your test the match page is on, and "
                               f"the match's kit.")
    rows = tree.kits()
    known = {_ref(r): r for r in rows}
    unknown = [k for k in want if k not in known]
    if unknown:
        raise SegmentFileError(f"{refused} Not in the database yet (add them with addKit "
                               f"first): {', '.join(unknown)}")
    a, b = (known[k] for k in want)
    if want[0] == want[1]:
        errors.append(f"both kits are {want[0]}")
    for k in want:
        if (known[k]["site"] or "") != site:
            errors.append(f"kit {k} is a {known[k]['site'] or 'no site recorded'} kit, not a "
                          f"{site} one")
    if not a.get("managed"):
        errors.append(f"kit {want[0]} is not one of your own {site} tests (managed), so its match "
                      f"pages can't be opened from it. Yours: {_mine_list(rows, site)}")
    if errors:
        raise SegmentFileError(f"{refused} Fix these first:\n- " + "\n- ".join(errors))
    pair = Pair(*sorted(want))
    stored = tree.match_segments([(pair.a, pair.b)]).get((pair.a, pair.b))
    if stored and (stored["segs"] or float(stored["total_cm"] or 0)):
        raise SegmentFileError(
            f"{refused} {pair.a} - {pair.b} already has shared DNA stored "
            f"({len(stored['segs'])} segment(s)), so it can't be recorded as sharing nothing. "
            f"If the match page really shows nothing now, the stored segments need looking at.")
    who = " and ".join(person_name(k) or f"kit {_ref(k)}" for k in (a, b))
    result = {"site": site, "first_kit": want[0], "kits": want, "names": [],
              "pairs": changes([pair], {(pair.a, pair.b): stored} if stored else {})}
    if stored:
        when = (stored.get("checked") or "")[:10]
        result["pairs"][0]["checked"] = when
        return result | {"summary": "no match already recorded",
                         "message": f"Already recorded: {who} share nothing on {site}"
                                    f"{f' (checked {when})' if when else ''}. Nothing changed."}
    summary = f"no match for {who} on {site}"
    if dry_run:
        return result | {"dry_run": True, "summary": summary,
                         "message": f"Dry run: would record {summary}. Nothing written."}
    tree.script(insert_sql([pair], {k: known[k]["kit_id"] for k in want}))
    today = date.today().isoformat()
    result["pairs"][0]["checked"] = today
    return result | {"summary": summary,
                     "message": f"Recorded {summary}, checked {today}."}
