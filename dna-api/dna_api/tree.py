"""Queries against the tree-app Postgres database: the WikiTree data (wikitree.person, ~41M
rows), its private extension (wikitree.tree_private), and the kits
(dna.kits and its site tables, read as dna.kit_list; tags on people in dna.person_tags) with
their matches and segments (the schema is in ../db).

A kit is one test on one site (GEDmatch, Ancestry, 23andMe, FTDNA or MyHeritage; a few old
kits have none recorded), known here by its kit_id. Only GEDmatch kits have a GEDmatch number (ged_id);
matches and segments are GEDmatch data and name kits by it.

Two ways in: `docker exec ... psql` into the container (the default;
needs no password), or a direct connection with psycopg when DNA_API_DATABASE_URL is set.

WikiTree IDs are looked up in wikitree.person by exact value so its index is used; a
case-insensitive scan of 41M rows takes most of a minute. Case-insensitivity is handled by
the caller (see catalog.py).
"""
import json
import subprocess
from contextvars import ContextVar
from typing import NamedTuple, Protocol

from .config import Settings

def given(p: str) -> str:
    """SQL for a WikiTree person's given names as shown. A profile that isn't public (privacy
    below 50) comes in the WikiTree data with its first name left out: given_names is just the middle
    initial(s) or blank, and preferred_name has the first name (Alex, given_names "Q.").
    WikiTree shows such a profile as "Alex Q. Example", so the preferred name goes first."""
    return (f"CASE WHEN {p}.privacy < 50 AND coalesce({p}.preferred_name, '') <> '' "
            f"AND NOT starts_with(coalesce({p}.given_names, ''), {p}.preferred_name) "
            f"THEN trim({p}.preferred_name || ' ' || coalesce({p}.given_names, '')) "
            f"ELSE {p}.given_names END")


# Everyone in the tree above the seed IDs (the seeds included), with each one's parents.
# tree_ancestry reads the WikiTree data and wikitree.tree_private as one tree.
ANCESTRY_SQL = f"""
SELECT a.wikitree_id, coalesce(a.father, ''), coalesce(a.mother, ''),
       coalesce(CASE WHEN a.private THEN a.given_names ELSE
                  (SELECT {given('p')} FROM wikitree.person p WHERE p.id = a.id) END, ''),
       coalesce(a.last_name_birth, '')
FROM tree_ancestry(string_to_array({{ids}}, ',')) a
"""

EXISTING_SQL = "SELECT x FROM unnest(string_to_array({ids}, ',')) x WHERE tree_id(x) IS NOT NULL"

# Exact WikiTree IDs -> whether the person is private, and their sex.
PEOPLE_SQL = """
SELECT p.wikitree_id, p.private::text, coalesce(p.gender, '')
FROM unnest(string_to_array({ids}, ',')) x CROSS JOIN LATERAL tree_person(x) p
"""

# The private extension of the tree, with the kits placed on each person, as one JSON array.
PRIVATE_SQL = """
SELECT coalesce(jsonb_agg(to_jsonb(t) - 'id' - 'created_at' - 'updated_at'
                          || jsonb_build_object('ged_ids', coalesce(k.ged_ids, '[]'::jsonb))
                          ORDER BY lower(t.wikitree_id)), '[]'::jsonb)::text
FROM wikitree.tree_private t
LEFT JOIN (SELECT private_id, jsonb_agg(ged_id ORDER BY ged_id) AS ged_ids
           FROM dna.kit_list WHERE private_id IS NOT NULL AND ged_id IS NOT NULL
           GROUP BY private_id) k ON k.private_id = t.id
"""

# Columns of tree_private that can be set, and how a text value is cast.
PRIVATE_FIELDS = {"given_names": "", "last_name_birth": "", "suffix": "", "gender": "",
                  "birth_year": "::smallint", "is_living": "::boolean", "father": "",
                  "mother": "", "notes": ""}

INSERT_PRIVATE_SQL = (
    "INSERT INTO wikitree.tree_private (wikitree_id, " + ", ".join(PRIVATE_FIELDS) + ") "
    "VALUES ({wikitree_id}, "
    + ", ".join("coalesce(nullif({is_living}, '')::boolean, true)" if f == "is_living"
                else f"nullif({{{f}}}, ''){cast}" for f, cast in PRIVATE_FIELDS.items())
    + ") RETURNING wikitree_id")

# A blank value leaves the column as it is; a column named in `clear` is set to NULL.
UPDATE_PRIVATE_SQL = (
    "UPDATE wikitree.tree_private SET "
    + ", ".join(f"{f} = CASE WHEN '{f}' = ANY(string_to_array({{clear}}, ',')) THEN NULL "
                f"ELSE coalesce(nullif({{{f}}}, ''){cast}, {f}) END"
                for f, cast in PRIVATE_FIELDS.items())
    + " WHERE wikitree_id = {wikitree_id} RETURNING wikitree_id")

# Move a kit to a person by WikiTree ID (sets dna.kits.private_id or person_id).
LINK_KIT_SQL = "SELECT dna.place_kit({kit_id}::int, {wikitree_id})"
# its site row goes with it (ON DELETE CASCADE)
DELETE_KIT_SQL = "DELETE FROM dna.kits WHERE kit_id = {kit_id}::int RETURNING kit_id"

# Give a private person a new ID: their row and their children's parent links. Kits point at
# them by number (private_id), so they follow without a change.
RENAME_PRIVATE_SQL = """
WITH r AS (UPDATE wikitree.tree_private SET wikitree_id = {new} WHERE wikitree_id = {old} RETURNING 1),
c AS (UPDATE wikitree.tree_private
      SET father = CASE WHEN father = {old} THEN {new} ELSE father END,
          mother = CASE WHEN mother = {old} THEN {new} ELSE mother END
      WHERE father = {old} OR mother = {old} RETURNING 1)
SELECT (SELECT count(*) FROM r), (SELECT count(*) FROM c)
"""

DELETE_PRIVATE_SQL = "DELETE FROM wikitree.tree_private WHERE wikitree_id = {wikitree_id} RETURNING wikitree_id"

# Parent overrides (wikitree.tree_parent_overrides), each with the parents the WikiTree data itself
# records for that person (wikitree_father / wikitree_mother), as one JSON array. A row is on the
# person's numeric id and its WikiTree ID is read through that; if the person has gone from
# the WikiTree data (e.g. merged on WikiTree), in_wikitree is false and the ID is the one stored with the row.
OVERRIDES_SQL = """
SELECT coalesce(jsonb_agg(jsonb_build_object(
         'wikitree_id', coalesce(p.wikitree_id, o.wikitree_id), 'father', o.father,
         'mother', o.mother, 'note', o.note,
         'created', o.created_at::date::text, 'updated', o.updated_at::date::text,
         'in_wikitree', p.id IS NOT NULL, 'wikitree_father', f.wikitree_id, 'wikitree_mother', m.wikitree_id)
         ORDER BY lower(coalesce(p.wikitree_id, o.wikitree_id))), '[]'::jsonb)::text
FROM wikitree.tree_parent_overrides o
LEFT JOIN wikitree.person p ON p.id = o.person_id
LEFT JOIN wikitree.person f ON f.id = p.father_id
LEFT JOIN wikitree.person m ON m.id = p.mother_id
"""

# Add or replace one person's override ('' = no override for that parent; a blank note keeps
# the one stored).
SET_OVERRIDE_SQL = """
INSERT INTO wikitree.tree_parent_overrides (person_id, wikitree_id, father, mother, note)
SELECT p.id, p.wikitree_id, nullif({father}, ''), nullif({mother}, ''), nullif({note}, '')
FROM wikitree.person p
WHERE p.id = (SELECT min(x.id) FROM wikitree.person x WHERE x.wikitree_id = {wikitree_id})
ON CONFLICT (person_id) DO UPDATE
  SET father = excluded.father, mother = excluded.mother,
      note = coalesce(excluded.note, wikitree.tree_parent_overrides.note)
RETURNING wikitree_id
"""

# By the person's WikiTree ID in the WikiTree data, or the one stored with a row whose person has gone.
DELETE_OVERRIDE_SQL = (
    "DELETE FROM wikitree.tree_parent_overrides o "
    "WHERE o.person_id IN (SELECT x.id FROM wikitree.person x WHERE x.wikitree_id = {wikitree_id}) "
    "OR o.wikitree_id = {wikitree_id} RETURNING o.wikitree_id")

# Notes on someone in the WikiTree data (wikitree.person_notes). A private person's are on their own row.
SET_NOTES_SQL = """
INSERT INTO wikitree.person_notes (person_id, notes)
SELECT p.id, {notes} FROM wikitree.person p
WHERE p.id = (SELECT min(x.id) FROM wikitree.person x WHERE x.wikitree_id = {wikitree_id})
ON CONFLICT (person_id) DO UPDATE SET notes = excluded.notes
RETURNING person_id
"""

DELETE_NOTES_SQL = (
    "DELETE FROM wikitree.person_notes WHERE person_id IN "
    "(SELECT x.id FROM wikitree.person x WHERE x.wikitree_id = {wikitree_id}) RETURNING person_id")

# All kits with their site's fields (dna.kit_list), the person each belongs to (read through
# person_id / private_id): their WikiTree ID, and the tester's name and sex, which are the
# person's (first_name = given names, surname = surname at birth), and the person's tags. One
# JSON array (jsonb text has no newlines or tabs).
KITS_SQL = f"""
SELECT coalesce(jsonb_agg(to_jsonb(k) - 'person_id' - 'private_id' - 'created_at' - 'updated_at'
                          || jsonb_build_object(
                            'tags', coalesce(t.tags, '[]'::jsonb),
                            'wikitree_id', w.wikitree_id, 'first_name', w.given_names,
                            'surname', w.last_name_birth, 'suffix', w.suffix, 'sex', w.sex)
                          ORDER BY k.ged_id NULLS LAST, k.kit_id), '[]'::jsonb)::text
FROM dna.kit_list k
LEFT JOIN LATERAL (
  SELECT t.wikitree_id, t.given_names, t.last_name_birth, t.suffix, t.gender::text AS sex
  FROM wikitree.tree_private t WHERE t.id = k.private_id
  UNION ALL
  SELECT p.wikitree_id, {given('p')}, p.last_name_birth, p.suffix, p.gender::text
  FROM wikitree.person p WHERE p.id = k.person_id
  LIMIT 1) w ON true
LEFT JOIN LATERAL (
  SELECT jsonb_agg(tg.label ORDER BY lower(tg.label)) AS tags
  FROM dna.person_tags pt JOIN dna.tags tg USING (tag_id)
  WHERE pt.person_id IS NOT DISTINCT FROM k.person_id AND pt.private_id IS NOT DISTINCT FROM k.private_id
  ) t ON true
"""


# Stored matches for some pairs ("KIT1 KIT2,...", kits named as the API names them), each
# with its site and its segments as JSON.
MATCH_SEGMENTS_SQL = """
SELECT m.ref_1, m.ref_2, m.total_cm::text, m.site,
       coalesce(jsonb_agg(jsonb_build_array(s.chromosome, s.start_pos, s.end_pos, s.cm))
                FILTER (WHERE s.segment_id IS NOT NULL), '[]'::jsonb)::text,
       to_char(m.created_at, 'YYYY-MM-DD')
FROM dna.match_list m LEFT JOIN dna.segments s USING (match_id)
WHERE least(m.ref_1, m.ref_2) || ' ' || greatest(m.ref_1, m.ref_2)
      = ANY(string_to_array({pairs}, ','))
GROUP BY m.match_id, m.ref_1, m.ref_2, m.total_cm, m.site, m.created_at
"""


# ---- reconstructed ancestors (dna.reconstructions) -----------------------------------------

# Every comparison some kits are in, with the segments' own ids so a reconstruction can point
# at the stored rows. LEFT JOIN: a pair that was compared and shares nothing comes back with
# an empty segment, which is what says a tested ancestor does *not* carry a stretch. The
# total comes too, because an empty segment means that only where the total is 0: a pair
# known from a matrix or a match list, whose segments have never been downloaded, has a total
# and no detail, and nothing can be read from where its segments are not.
KIT_SEGMENTS_SQL = """
SELECT m.ref_1, m.ref_2, m.site,
       coalesce(s.segment_id::text, ''), coalesce(s.chromosome::text, ''),
       coalesce(s.start_pos::text, ''), coalesce(s.end_pos::text, ''), coalesce(s.cm::text, ''),
       coalesce(m.total_cm::text, '0')
FROM dna.match_list m LEFT JOIN dna.segments s USING (match_id)
WHERE {kits} = ''
   OR m.ref_1 = ANY(string_to_array({kits}, ',')) OR m.ref_2 = ANY(string_to_array({kits}, ','))
"""

# A rebuild replaces what these kits contributed, leaving other testers' work alone.
CLEAR_RECONSTRUCTION_SQL = ("DELETE FROM dna.reconstruction_segments "
                            "WHERE base_kit_id = ANY(string_to_array({kits}, ',')::int[]) "
                            "RETURNING segment_id")

# The rows of one rebuild, as JSON: {min_cm, max_gens, rows: [{ancestor, segment_id,
# base_kit_id, method, confidence, lines}, ...]}. Each ancestor gets (or keeps) one
# reconstruction row; the segments are then hung off it.
SAVE_RECONSTRUCTION_SQL = """
WITH plan AS (SELECT {payload}::jsonb AS j),
rows AS (SELECT * FROM plan, jsonb_to_recordset(j->'rows')
         AS r(ancestor text, segment_id int, base_kit_id int, method text,
              confidence text, lines int, copy text, reference_kit text)),
who AS (SELECT DISTINCT r.ancestor,
          (SELECT t.id FROM wikitree.tree_private t WHERE t.wikitree_id = r.ancestor) AS priv,
          (SELECT min(p.id) FROM wikitree.person p WHERE p.wikitree_id = r.ancestor) AS pers
        FROM rows r),
ins_pers AS (INSERT INTO dna.reconstructions (person_id, min_cm, max_gens)
        SELECT who.pers, (SELECT (j->>'min_cm')::numeric FROM plan),
               (SELECT (j->>'max_gens')::smallint FROM plan)
        FROM who WHERE who.priv IS NULL AND who.pers IS NOT NULL
        ON CONFLICT (person_id) WHERE person_id IS NOT NULL
        DO UPDATE SET built_at = now(), min_cm = excluded.min_cm, max_gens = excluded.max_gens
        RETURNING reconstruction_id, person_id, private_id),
ins_priv AS (INSERT INTO dna.reconstructions (private_id, min_cm, max_gens)
        SELECT who.priv, (SELECT (j->>'min_cm')::numeric FROM plan),
               (SELECT (j->>'max_gens')::smallint FROM plan)
        FROM who WHERE who.priv IS NOT NULL
        ON CONFLICT (private_id) WHERE private_id IS NOT NULL
        DO UPDATE SET built_at = now(), min_cm = excluded.min_cm, max_gens = excluded.max_gens
        RETURNING reconstruction_id, person_id, private_id),
mine AS (SELECT * FROM ins_pers UNION ALL SELECT * FROM ins_priv
         UNION ALL SELECT reconstruction_id, person_id, private_id FROM dna.reconstructions),
ins_seg AS (INSERT INTO dna.reconstruction_segments
        (reconstruction_id, segment_id, base_kit_id, method, confidence, lines, copy,
         reference_kit_id)
        SELECT DISTINCT ON (mine.reconstruction_id, r.segment_id, r.base_kit_id)
               mine.reconstruction_id, r.segment_id, r.base_kit_id, r.method, r.confidence,
               r.lines, r.copy, ref.kit_id
        FROM rows r JOIN who w ON w.ancestor = r.ancestor
        LEFT JOIN dna.kits ref ON r.reference_kit IS NOT NULL
                              AND dna.kit_ref(ref.kit_id) = r.reference_kit
        JOIN mine ON (mine.private_id = w.priv OR (w.priv IS NULL AND mine.person_id = w.pers))
        ON CONFLICT DO NOTHING
        RETURNING 1)
SELECT (SELECT count(*) FROM ins_seg)::text
"""

# A reconstruction with nothing left in it is not one.
PRUNE_RECONSTRUCTIONS_SQL = ("DELETE FROM dna.reconstructions r WHERE NOT EXISTS "
                             "(SELECT 1 FROM dna.reconstruction_segments x "
                             "WHERE x.reconstruction_id = r.reconstruction_id) "
                             "RETURNING r.reconstruction_id")

# Every stored assignment (or one ancestor's, when an ID is given), with where it came from.
RECONSTRUCTION_ROWS_SQL = """
SELECT coalesce(tp.wikitree_id, pp.wikitree_id), r.built_at::text, r.min_cm::text,
       s.segment_id::text, s.chromosome::text, s.start_pos::text, s.end_pos::text, s.cm::text,
       x.method, x.confidence, coalesce(x.lines::text, ''), coalesce(x.copy, ''),
       coalesce(dna.kit_ref(x.reference_kit_id), ''),
       dna.kit_ref(x.base_kit_id), dna.kit_ref(o.kit_id),
       coalesce(ot.wikitree_id, op.wikitree_id, ''), m.site
FROM dna.reconstruction_segments x
JOIN dna.reconstructions r USING (reconstruction_id)
JOIN dna.segments s USING (segment_id)
JOIN dna.match_list m ON m.match_id = s.match_id
JOIN dna.kits o ON o.kit_id = CASE WHEN m.kit_id_1 = x.base_kit_id THEN m.kit_id_2
                                   ELSE m.kit_id_1 END
LEFT JOIN wikitree.tree_private tp ON tp.id = r.private_id
LEFT JOIN wikitree.person pp ON pp.id = r.person_id
LEFT JOIN wikitree.tree_private ot ON ot.id = o.private_id
LEFT JOIN wikitree.person op ON op.id = o.person_id
WHERE {ancestor} = '' OR lower(coalesce(tp.wikitree_id, pp.wikitree_id)) = lower({ancestor})
ORDER BY 1, s.chromosome, s.start_pos
"""

# ---- which copy a segment sits on (dna.segment_sides) --------------------------------------

# The sorting is a cache of what sides.py works out, so a rebuild throws away what these kits
# had and writes this run's. Delete and insert are separate statements: in one statement the
# insert would meet the index entries of the rows being deleted beside it.
CLEAR_SEGMENT_SIDES_SQL = ("DELETE FROM dna.segment_sides "
                           "WHERE base_kit_id = ANY(string_to_array({kits}, ',')::int[]) "
                           "RETURNING segment_id")
CLEAR_SIDE_CONFLICTS_SQL = ("DELETE FROM dna.side_conflicts "
                            "WHERE base_kit_id = ANY(string_to_array({kits}, ',')::int[]) "
                            "RETURNING conflict_id")

SAVE_SEGMENT_SIDES_SQL = """
WITH plan AS (SELECT {payload}::jsonb AS j),
rows AS (SELECT * FROM plan, jsonb_to_recordset(j->'rows')
         AS r(base_kit_id int, segment_id int, cluster text, side text, strength text,
              firm_links int, soft_links int)),
cf AS (SELECT * FROM plan, jsonb_to_recordset(j->'conflicts')
       AS c(base_kit_id int, segment_a int, segment_b int, chromosome int, start_pos bigint,
            end_pos bigint, overlap_cm numeric, says text, against text)),
ins AS (INSERT INTO dna.segment_sides
            (base_kit_id, segment_id, cluster, side, strength, firm_links, soft_links)
        SELECT base_kit_id, segment_id, cluster, side, strength, firm_links, soft_links
        FROM rows ON CONFLICT DO NOTHING RETURNING 1),
ins_cf AS (INSERT INTO dna.side_conflicts
            (base_kit_id, segment_a, segment_b, chromosome, start_pos, end_pos, overlap_cm,
             says, against)
        SELECT base_kit_id, segment_a, segment_b, chromosome, start_pos, end_pos, overlap_cm,
               says, against FROM cf RETURNING 1)
SELECT ((SELECT count(*) FROM ins) + (SELECT count(*) FROM ins_cf))::text
"""

SEGMENT_SIDES_SQL = """
SELECT s.chromosome::text, s.start_pos::text, s.end_pos::text, s.cm::text,
       coalesce(ot.wikitree_id, op.wikitree_id, ''), dna.kit_ref(o.kit_id),
       coalesce(x.cluster, ''), coalesce(x.side, ''), coalesce(x.strength, ''),
       x.firm_links::text, x.soft_links::text, dna.kit_ref(x.base_kit_id), m.site,
       s.segment_id::text
FROM dna.segment_sides x
JOIN dna.segments s USING (segment_id)
JOIN dna.match_list m ON m.match_id = s.match_id
JOIN dna.kits o ON o.kit_id = CASE WHEN m.kit_id_1 = x.base_kit_id THEN m.kit_id_2
                                   ELSE m.kit_id_1 END
LEFT JOIN wikitree.tree_private ot ON ot.id = o.private_id
LEFT JOIN wikitree.person op ON op.id = o.person_id
WHERE x.base_kit_id = ANY(string_to_array({kits}, ',')::int[])
ORDER BY s.chromosome, s.start_pos, s.end_pos
"""

SIDE_CONFLICTS_SQL = """
SELECT c.chromosome::text, c.start_pos::text, c.end_pos::text, c.overlap_cm::text,
       coalesce(at.wikitree_id, ap.wikitree_id, ''), coalesce(bt.wikitree_id, bp.wikitree_id, ''),
       dna.kit_ref(ka.kit_id), dna.kit_ref(kb.kit_id), c.says, c.against,
       dna.kit_ref(c.base_kit_id)
FROM dna.side_conflicts c
JOIN dna.segments sa ON sa.segment_id = c.segment_a
JOIN dna.segments sb ON sb.segment_id = c.segment_b
JOIN dna.match_list ma ON ma.match_id = sa.match_id
JOIN dna.match_list mb ON mb.match_id = sb.match_id
JOIN dna.kits ka ON ka.kit_id = CASE WHEN ma.kit_id_1 = c.base_kit_id THEN ma.kit_id_2
                                     ELSE ma.kit_id_1 END
JOIN dna.kits kb ON kb.kit_id = CASE WHEN mb.kit_id_1 = c.base_kit_id THEN mb.kit_id_2
                                     ELSE mb.kit_id_1 END
LEFT JOIN wikitree.tree_private at ON at.id = ka.private_id
LEFT JOIN wikitree.person ap ON ap.id = ka.person_id
LEFT JOIN wikitree.tree_private bt ON bt.id = kb.private_id
LEFT JOIN wikitree.person bp ON bp.id = kb.person_id
WHERE c.base_kit_id = ANY(string_to_array({kits}, ',')::int[])
ORDER BY c.chromosome, c.start_pos
"""

# the person by WikiTree ID: private people first, then the WikiTree data
_WHO =("WITH who AS (SELECT (SELECT t.id FROM wikitree.tree_private t WHERE t.wikitree_id = {wikitree_id}) AS priv, "
        "(SELECT min(p.id) FROM wikitree.person p WHERE p.wikitree_id = {wikitree_id}) AS pers) ")

# ---- one person, from the WikiTree data or the private tree -------------------------------------------


def _date(col: str) -> str:
    """A WikiTree date as text, only as far as it is known: 1780, 1780-12 or 1780-12-01 (a private
    person's birth year reads the same way)."""
    return (f"CASE p.{col}_precision WHEN 'year' THEN to_char(p.{col}, 'FMYYYY') "
            f"WHEN 'month' THEN to_char(p.{col}, 'FMYYYY-MM') ELSE p.{col}::text END")


PERSON_SQL = f"""
SELECT to_jsonb(x)::text FROM (
  SELECT t.wikitree_id, true AS private, t.placeholder, t.given_names, t.last_name_birth, t.suffix,
         t.gender::text AS sex, t.birth_year::text AS birth_date, NULL::text AS birth_place,
         NULL::text AS death_date, NULL::text AS death_place, t.is_living, t.father, t.mother,
         t.notes
  FROM wikitree.tree_private t WHERE t.wikitree_id = {{wikitree_id}}
  UNION ALL
  SELECT p.wikitree_id, false, false, {given('p')}, p.last_name_birth, p.suffix, p.gender::text,
         {_date('birth_date')}, p.birth_place, {_date('death_date')}, p.death_place,
         p.is_living,
         coalesce(o.father, f.wikitree_id), coalesce(o.mother, m.wikitree_id), n.notes
  FROM wikitree.person p
  LEFT JOIN wikitree.person_notes n ON n.person_id = p.id
  LEFT JOIN wikitree.person f ON f.id = p.father_id
  LEFT JOIN wikitree.person m ON m.id = p.mother_id
  LEFT JOIN wikitree.tree_parent_overrides o ON o.person_id = p.id
  WHERE p.wikitree_id = {{wikitree_id}}
    AND NOT EXISTS (SELECT 1 FROM wikitree.tree_private t WHERE t.wikitree_id = {{wikitree_id}})
) x LIMIT 1
"""

CHILDREN_SQL = "SELECT DISTINCT wikitree_id FROM tree_children({wikitree_id}) ORDER BY wikitree_id"

# ---- matches and segments ---------------------------------------------------------------------

# Every stored comparison involving one kit (named as the API names it), with its segments,
# as one JSON array.
KIT_MATCHES_SQL = """
SELECT coalesce(jsonb_agg(jsonb_build_object(
           'other', CASE WHEN m.ref_1 = {kit} THEN m.ref_2 ELSE m.ref_1 END,
           'total_cm', m.total_cm, 'site', m.site,
           'checked', to_char(m.created_at, 'YYYY-MM-DD'),
           'segs', (SELECT coalesce(jsonb_agg(jsonb_build_array(s.chromosome, s.start_pos, s.end_pos,
                                                                s.cm, s.snps)), '[]'::jsonb)
                    FROM dna.segments s WHERE s.match_id = m.match_id))), '[]'::jsonb)::text
FROM dna.match_list m WHERE m.ref_1 = {kit} OR m.ref_2 = {kit}
"""

# Pairs among some kits ("KIT1,KIT2,...") that need no more comparing: either segments are
# stored, or they were compared and share nothing (total 0). A pair with only a matrix total
# is not settled, since the segments are still wanted.
SETTLED_PAIRS_SQL = """
SELECT least(m.ref_1, m.ref_2), greatest(m.ref_1, m.ref_2)
FROM dna.match_list m
WHERE m.ref_1 = ANY(string_to_array({ids}, ',')) AND m.ref_2 = ANY(string_to_array({ids}, ','))
  AND (m.total_cm = 0 OR EXISTS (SELECT 1 FROM dna.segments s WHERE s.match_id = m.match_id))
"""

# ---- editing kits (dna.kits and the site tables) ----------------------------------------------

SITES = ("GEDmatch", "Ancestry", "23andMe", "FTDNA", "MyHeritage")
# What each site keeps of its own, in its own table. Every new kit is on a site; "" is one of
# the few left from before that rule (site not recorded), which keeps nothing but notes and
# waits to be given its site (a new kit on the right site) or deleted.
SITE_TABLES = {"GEDmatch": "dna.kits_gedmatch", "Ancestry": "dna.kits_ancestry",
               "23andMe": "dna.kits_23andme", "FTDNA": "dna.kits_ftdna", "MyHeritage": "dna.kits_mh"}
SITE_FIELDS = {"GEDmatch": ("ged_id",), "Ancestry": ("ancestry_id",),
               "23andMe": ("y_haplogroup", "mt_haplogroup"),
               "FTDNA": ("ftdna_kit", "y_haplogroup", "mt_haplogroup"), "MyHeritage": ("mh_id",),
               "": ()}
# Every field a kit can have, for the parameters ('' = blank). The person a kit belongs to is set by WikiTree ID instead.
KIT_FIELDS = ("notes", "managed", "ged_id", "ancestry_id", "ftdna_kit", "mh_id",
              "y_haplogroup", "mt_haplogroup")
# Fields on dna.kits itself, so every site has them (the rest live on the site's own table).
KIT_OWN_FIELDS = ("notes", "managed")


def _kit_value(f: str) -> str:
    if f == "managed":
        return "nullif({managed}, '')::boolean"
    if f == "ancestry_id":
        return "nullif({ancestry_id}, '')::uuid"
    if f == "ged_id":
        return "upper(nullif({ged_id}, ''))"
    return f"nullif({{{f}}}, '')"


def insert_kit_sql(site: str) -> str:
    """A new kit of `site` on the person with this WikiTree ID (dna.person_ref raises if there
    is nobody), with its site row, in one statement; a SELECT over the inserts, so psql prints
    only the new kit_id."""
    sql = ("WITH k AS (INSERT INTO dna.kits (site, person_id, private_id, notes, managed) SELECT "
           f"{repr(site) if site else 'NULL'}, r.person_id, r.private_id, {_kit_value('notes')}, "
           f"coalesce({_kit_value('managed')}, false) "
           "FROM dna.person_ref({wikitree_id}) r RETURNING kit_id)")
    if site in SITE_TABLES:
        fields = SITE_FIELDS[site]
        vals = [_kit_value(f) for f in fields]
        sql += (f", s AS (INSERT INTO {SITE_TABLES[site]} (kit_id{''.join(', ' + f for f in fields)}) "
                f"SELECT kit_id{''.join(', ' + v for v in vals)} FROM k RETURNING 1)")
    return sql + " SELECT kit_id FROM k"


def update_kit_sql(site: str) -> str:
    """Set a kit's non-blank values and clear the `clear` ones: its notes on dna.kits, the rest
    on its site row (made if it has none yet). One statement."""
    keep = "CASE WHEN '{f}' = ANY(string_to_array({{clear}}, ',')) THEN {c} ELSE coalesce({v}, {old}) END"
    sql = ("WITH k AS (UPDATE dna.kits SET notes = "
           + keep.format(f="notes", c="NULL", v=_kit_value("notes"), old="notes")
           + ", managed = coalesce(" + _kit_value("managed") + ", managed)"
           + ", updated_at = now() WHERE kit_id = {kit_id}::int RETURNING kit_id)")
    fields = SITE_FIELDS.get(site, ())
    if site in SITE_TABLES and fields:
        table = SITE_TABLES[site]
        sets = ", ".join(f"{f} = " + keep.format(f=f, c="NULL", v=_kit_value(f), old=f"{table}.{f}")
                         for f in fields)
        firsts = ", ".join(_kit_value(f) for f in fields)
        # an UPDATE of the site row, or an INSERT when there is none yet (not ON CONFLICT: the
        # proposed row's NOT NULLs, ged_id's, are checked before the conflict is)
        sql += (f", s AS (UPDATE {table} AS x SET {sets.replace(table + '.', 'x.')} "
                f"FROM k WHERE x.kit_id = k.kit_id RETURNING 1)"
                f", i AS (INSERT INTO {table} (kit_id, {', '.join(fields)}) "
                f"SELECT kit_id, {firsts} FROM k "
                f"WHERE NOT EXISTS (SELECT 1 FROM {table} y WHERE y.kit_id = k.kit_id) RETURNING 1)")
    return sql + " SELECT kit_id FROM k"


# Tags are on people (dna.person_tags), linked like kits.
ADD_PERSON_TAGS_SQL = """
WITH l AS (SELECT DISTINCT ON (lower(x)) x AS label FROM unnest(string_to_array({tags}, ';')) x),
n AS (INSERT INTO dna.tags (label) SELECT label FROM l
      WHERE NOT EXISTS (SELECT 1 FROM dna.tags t WHERE lower(t.label) = lower(l.label))
      RETURNING tag_id, label),
r AS (SELECT * FROM dna.person_ref({wikitree_id}))
INSERT INTO dna.person_tags (tag_id, person_id, private_id)
  SELECT x.tag_id, r.person_id, r.private_id
  FROM (SELECT tag_id FROM n UNION SELECT t.tag_id FROM dna.tags t
                                 JOIN l ON lower(t.label) = lower(l.label)) x, r
  ON CONFLICT DO NOTHING RETURNING tag_id
"""

REMOVE_PERSON_TAGS_SQL = """
WITH r AS (SELECT * FROM dna.person_ref({wikitree_id}))
DELETE FROM dna.person_tags pt USING dna.tags t, r
WHERE pt.tag_id = t.tag_id
  AND pt.person_id IS NOT DISTINCT FROM r.person_id AND pt.private_id IS NOT DISTINCT FROM r.private_id
  AND lower(t.label) = ANY(SELECT lower(x) FROM unnest(string_to_array({tags}, ';')) x)
RETURNING pt.tag_id
"""

# The tags on the person with this WikiTree ID.
PERSON_TAGS_SQL = """
WITH r AS (SELECT * FROM dna.person_ref({wikitree_id}))
SELECT t.label FROM dna.person_tags pt JOIN dna.tags t USING (tag_id), r
WHERE pt.person_id IS NOT DISTINCT FROM r.person_id AND pt.private_id IS NOT DISTINCT FROM r.private_id
ORDER BY lower(t.label)
"""

TAGS_SQL = """
SELECT t.label, count(pt.tag_id) FROM dna.tags t LEFT JOIN dna.person_tags pt USING (tag_id)
GROUP BY t.tag_id, t.label ORDER BY lower(t.label)
"""

# ---- people as one tree, for the web app ------------------------------------------------

# One summary row per person: WikiTree's columns, and the same names for a private person
# (birth_date is just their birth year; they have no places or death date). Parents have the
# overrides applied.
_WIKITREE_SUMMARY = f"""
  SELECT p.wikitree_id, false AS private, false AS placeholder, {given('p')} AS given_names, p.last_name_birth,
         p.last_name_current, p.suffix, p.gender::text AS sex, {_date('birth_date')} AS birth_date,
         {_date('death_date')} AS death_date, p.birth_place, p.death_place, p.is_living,
         coalesce(o.father, f.wikitree_id) AS father, coalesce(o.mother, m.wikitree_id) AS mother
  FROM wikitree.person p
  LEFT JOIN wikitree.person f ON f.id = p.father_id
  LEFT JOIN wikitree.person m ON m.id = p.mother_id
  LEFT JOIN wikitree.tree_parent_overrides o ON o.person_id = p.id"""
_PRIVATE_SUMMARY = """
  SELECT t.wikitree_id, true AS private, t.placeholder, t.given_names, t.last_name_birth,
         NULL::text AS last_name_current, t.suffix, t.gender::text AS sex, t.birth_year::text AS birth_date,
         NULL::text AS death_date, NULL::text AS birth_place, NULL::text AS death_place,
         t.is_living, t.father, t.mother
  FROM wikitree.tree_private t"""

# Summary rows for exact WikiTree IDs (separated by ','), private people first.
PEOPLE_DETAILS_SQL = f"""
SELECT coalesce(jsonb_agg(to_jsonb(x)), '[]'::jsonb)::text FROM (
  {_PRIVATE_SUMMARY} WHERE t.wikitree_id = ANY(string_to_array({{ids}}, ','))
  UNION ALL
  {_WIKITREE_SUMMARY} WHERE p.wikitree_id = ANY(string_to_array({{ids}}, ','))
    AND NOT EXISTS (SELECT 1 FROM wikitree.tree_private t WHERE t.wikitree_id = p.wikitree_id)
) x
"""

# Must match the trigram index expression in tree-app's db/import.sql, or a place search
# can't use the index.
_PLACES = "(coalesce(p.birth_place, '') || ' | ' || coalesce(p.death_place, ''))"


def search_sql(prefix: bool, given: bool, born_from: bool, born_to: bool, place: bool) -> str:
    """The people search, shaped by which filters are given (the values are parameters:
    s = lower-case surname, given1/given2 = LIKE patterns for a first or later given name,
    born_from, born_to = years, place = an ILIKE pattern, lim). Surnames are matched against
    the surname at birth or the current one, using the (lower(surname), birth_date) indexes,
    each branch stopping at the limit. Private people are searched too (no place filter:
    they have no places), and hide a WikiTree row with the same ID."""
    def surname(col: str) -> str:
        return (f"lower({col}) LIKE {{s_like}}" if prefix else f"lower({col}) = {{s}}")

    def filters(given_cols: tuple[str, ...], year: str) -> str:
        out = ""
        if given:
            out += " AND (" + " OR ".join(
                f"lower({c}) LIKE {{given1}} OR lower({c}) LIKE {{given2}}" for c in given_cols) + ")"
        if born_from:
            out += f" AND {year} >= {{born_from}}::int"
        if born_to:
            out += f" AND {year} <= {{born_to}}::int"
        return out

    wt_f = filters(("p.given_names", "p.preferred_name"), "extract(year FROM p.birth_date)")
    if place:
        wt_f += f" AND {_PLACES} ILIKE {{place}}"
    order = "lower(p.{col}) USING ~<~, p.birth_date" if prefix else "p.birth_date"
    if place:
        # one query: Postgres can intersect both surname indexes with the place index
        wt = (f"({_WIKITREE_SUMMARY} WHERE ({surname('p.last_name_birth')} OR "
                f"{surname('p.last_name_current')}){wt_f} "
                f"ORDER BY p.birth_date LIMIT {{lim}}::int)")
    else:
        wt = " UNION ".join(
            f"({_WIKITREE_SUMMARY} WHERE {surname('p.' + col)}{wt_f} "
            f"ORDER BY {order.format(col=col)} LIMIT {{lim}}::int)"
            for col in ("last_name_birth", "last_name_current"))
    private = "" if place else (
        f" UNION ALL {_PRIVATE_SUMMARY} WHERE {surname('t.last_name_birth')}"
        + filters(("t.given_names",), "t.birth_year"))
    return f"""
SELECT coalesce(jsonb_agg(to_jsonb(r) ORDER BY {"lower(coalesce(r.last_name_birth, r.last_name_current)), " if prefix else ""}
                                       r.birth_date NULLS LAST, r.wikitree_id), '[]'::jsonb)::text
FROM (
  SELECT * FROM (
    SELECT d.* FROM ({wt}) d
    WHERE NOT EXISTS (SELECT 1 FROM wikitree.tree_private t WHERE t.wikitree_id = d.wikitree_id)
    {private}
  ) a
  ORDER BY {"lower(coalesce(a.last_name_birth, a.last_name_current)), " if prefix else ""}a.birth_date NULLS LAST, a.wikitree_id
  LIMIT {{lim}}::int
) r
"""


# ---- merging a duplicate profile (dna.merge_people) ---------------------------------------

# What a merge would carry beyond the kits and tags (read elsewhere): each side's
# reconstruction, the documented ties naming them, and any stored comparison between one's
# kits and the other's, as JSON.
MERGE_EXTRAS_SQL = """
WITH who AS (SELECT w.side, w.wikitree_id, r.person_id, r.private_id
             FROM (VALUES ('duplicate', {duplicate}), ('survivor', {survivor})) w(side, wikitree_id)
             CROSS JOIN LATERAL dna.person_ref(w.wikitree_id) r),
side AS (
  SELECT w.side, jsonb_build_object(
    'reconstruction', (SELECT jsonb_build_object('built_at', r.built_at,
                                 'segments', (SELECT count(*) FROM dna.reconstruction_segments s
                                              WHERE s.reconstruction_id = r.reconstruction_id))
                       FROM dna.reconstructions r
                       WHERE r.person_id IS NOT DISTINCT FROM w.person_id
                         AND r.private_id IS NOT DISTINCT FROM w.private_id),
    'documented_ties', (SELECT count(*) FROM wikitree.documented_tie t
                        WHERE w.wikitree_id IN (t.from_wikitree, t.to_wikitree))
  ) AS j
  FROM who w),
kd AS (SELECT k.kit_id FROM dna.kits k JOIN who w ON w.side = 'duplicate'
       AND k.person_id IS NOT DISTINCT FROM w.person_id AND k.private_id IS NOT DISTINCT FROM w.private_id),
ks AS (SELECT k.kit_id FROM dna.kits k JOIN who w ON w.side = 'survivor'
       AND k.person_id IS NOT DISTINCT FROM w.person_id AND k.private_id IS NOT DISTINCT FROM w.private_id)
SELECT (jsonb_object_agg(side.side, side.j) || jsonb_build_object('cross_matches',
  (SELECT coalesce(jsonb_agg(jsonb_build_object('kit_1', m.ref_1, 'kit_2', m.ref_2, 'site', m.site,
                                                'total_cm', m.total_cm)), '[]'::jsonb)
   FROM dna.match_list m
   WHERE (m.kit_id_1 IN (SELECT kit_id FROM kd) AND m.kit_id_2 IN (SELECT kit_id FROM ks))
      OR (m.kit_id_2 IN (SELECT kit_id FROM kd) AND m.kit_id_1 IN (SELECT kit_id FROM ks)))))::text
FROM side
"""

MERGE_SQL = "SELECT dna.merge_people({duplicate}, {survivor}, {choices}::jsonb)::text"

# Past merges, newest first (without the before-images, which can be large).
MERGES_SQL = """
SELECT coalesce(jsonb_agg(jsonb_build_object('merge_id', m.merge_id, 'merged_at', m.merged_at,
                                             'duplicate', m.duplicate, 'survivor', m.survivor,
                                             'summary', m.summary)
                          ORDER BY m.merged_at DESC), '[]'::jsonb)::text
FROM dna.person_merges m
WHERE {wikitree_id} = '' OR {wikitree_id} IN (m.duplicate, m.survivor)
"""

# ---- undo (dna.undo_change) -----------------------------------------------------------------

# Changes made in the app, newest first. One that came to nothing (someone added for a form that
# then failed, and taken out again) has no rows.
CHANGES_SQL = """
SELECT coalesce(jsonb_agg(to_jsonb(x) - 'seq' ORDER BY x.seq DESC), '[]'::jsonb)::text
FROM (SELECT c.seq, c.change_id, c.label, c.made_at, u.made_at AS undone_at
      FROM dna.changes c LEFT JOIN dna.changes u ON u.undoes = c.change_id
      WHERE c.undoes IS NULL AND EXISTS (SELECT 1 FROM dna.change_rows r WHERE r.change_id = c.change_id)
      ORDER BY c.seq DESC LIMIT {limit}::int) x
"""

UNDO_CHANGE_SQL = "SELECT dna.undo_change({change_id}::uuid, {again} <> '')::text"

# The change being made, as (id, label): the app sets it for the length of a request, and what the
# request's statements do is then recorded under it.
CHANGE: ContextVar[tuple[str, str] | None] = ContextVar("change", default=None)
NAME_CHANGE_SQL = ("SELECT set_config('cognate.change', {change_id}, false) AS a, "
                   "set_config('cognate.change_label', {label}, false) AS b")


# ---- fetching from WikiTree (wikitree.fetch_jobs; the worker is sync.py) -----------------------

# A stand-in is someone who has died, entered under a real WikiTree ID, whose profile hasn't
# been fetched yet. This queues the ones that `{which}` picks out.
_QUEUE_STANDINS = """INSERT INTO wikitree.fetch_jobs (kind, wikitree_id, reason)
  SELECT 'ancestors', t.wikitree_id, 'added' FROM wikitree.tree_private t
  WHERE NOT t.is_living AND NOT t.placeholder AND {which}
  ON CONFLICT DO NOTHING RETURNING job_id"""
_NEVER_TRIED = ("NOT EXISTS (SELECT 1 FROM wikitree.fetch_jobs j WHERE j.kind = 'ancestors' "
                "AND lower(j.wikitree_id) = lower(t.wikitree_id))")

# Queue a fetch: of one person's ancestors, or with a blank ID of everyone (and of any stand-in
# still without its profile). One that is already waiting is brought forward instead.
ADD_FETCH_JOB_SQL = f"""
WITH old AS (UPDATE wikitree.fetch_jobs j
  SET not_before = now(), attempts = 0, reason = CASE WHEN j.state = 'queued' THEN {{reason}} ELSE j.reason END
  WHERE j.state IN ('queued', 'running') AND coalesce(lower(j.wikitree_id), '') = lower({{wikitree_id}})
  RETURNING j.*),
new AS (INSERT INTO wikitree.fetch_jobs (kind, wikitree_id, reason)
  SELECT CASE WHEN {{wikitree_id}} = '' THEN 'refresh' ELSE 'ancestors' END, nullif({{wikitree_id}}, ''), {{reason}}
  WHERE NOT EXISTS (SELECT 1 FROM old)
  ON CONFLICT DO NOTHING RETURNING *),
standins AS ({_QUEUE_STANDINS.format(which="{wikitree_id} = ''")})
SELECT to_jsonb(x)::text FROM (SELECT * FROM old UNION ALL SELECT * FROM new) x LIMIT 1
"""

REQUEUE_FETCH_JOBS_SQL = """
UPDATE wikitree.fetch_jobs SET state = 'queued', not_before = now(), attempts = 0
WHERE state = 'running' RETURNING job_id
"""

# Stand-ins nobody has asked WikiTree about yet. Old finished jobs go.
QUEUE_NEW_STANDINS_SQL = f"""
WITH standins AS ({_QUEUE_STANDINS.format(which=_NEVER_TRIED)}),
old AS (DELETE FROM wikitree.fetch_jobs j WHERE j.state = 'done'
  AND j.finished_at < now() - interval '90 days'
  AND EXISTS (SELECT 1 FROM wikitree.fetch_jobs n WHERE n.kind = j.kind AND n.state = 'done' AND n.job_id > j.job_id)
  RETURNING job_id)
SELECT count(*) FROM standins
"""

# People who were just added come before a refresh of everyone.
NEXT_FETCH_JOB_SQL = """
UPDATE wikitree.fetch_jobs j
SET state = 'running', started_at = now(), attempts = j.attempts + 1, message = NULL
WHERE j.job_id = (SELECT x.job_id FROM wikitree.fetch_jobs x
                  WHERE x.state = 'queued' AND x.not_before <= now()
                    AND ({only_people} = '' OR x.kind = 'ancestors')
                  ORDER BY x.kind = 'refresh', x.job_id LIMIT 1)
RETURNING to_jsonb(j)::text
"""

UPDATE_FETCH_JOB_SQL = """
UPDATE wikitree.fetch_jobs
SET state = {state}, total = nullif({total}, '')::int, done = {done}::int, added = {added}::int,
    changed = {changed}::int, message = nullif({message}, ''),
    attempts = CASE WHEN {saved} = '' THEN attempts ELSE 1 END,
    not_before = now() + {minutes}::int * interval '1 minute',
    finished_at = CASE WHEN {state} IN ('done', 'failed') THEN now() END
WHERE job_id = {job_id}::int RETURNING job_id
"""

SAVE_PROFILES_SQL = "SELECT wikitree.save_people({profiles}::jsonb, {moved}::jsonb, {asked}::jsonb)::text"

# Profiles merged on WikiTree that people here still name as a parent, though they never were here.
RELINK_PARENTS_SQL = """
UPDATE wikitree.person x
SET father_id = coalesce(({moved}::jsonb->>x.father_id::text)::int, x.father_id),
    mother_id = coalesce(({moved}::jsonb->>x.mother_id::text)::int, x.mother_id)
WHERE {moved}::jsonb ? x.father_id::text OR {moved}::jsonb ? x.mother_id::text RETURNING id
"""

# Everyone from WikiTree, or one person and those above them; only those last fetched before a moment.
_NOT_SINCE = "({before} = '' OR x.fetched_at IS NULL OR x.fetched_at < nullif({before}, '')::timestamptz)"
WIKITREE_IDS_SQL = f"SELECT x.id FROM wikitree.person x WHERE {_NOT_SINCE} ORDER BY x.id"
LINE_IDS_SQL = f"""
WITH RECURSIVE up(id) AS (
  SELECT {{person}}::int
  UNION
  SELECT q.id FROM up JOIN wikitree.person x ON x.id = up.id
  CROSS JOIN LATERAL (VALUES (x.father_id), (x.mother_id)) q(id) WHERE q.id IS NOT NULL)
SELECT x.id FROM up JOIN wikitree.person x ON x.id = up.id WHERE {_NOT_SINCE} ORDER BY x.id
"""

# Parents WikiTree has who aren't here yet: of anyone here, or of one person and everyone above them.
_HERE = ("EXISTS (SELECT 1 FROM wikitree.person y WHERE y.id = {0}) "
         "OR EXISTS (SELECT 1 FROM wikitree.tree_private y WHERE y.wt_id = {0})")
MISSING_PARENTS_SQL = f"""
SELECT DISTINCT q.id FROM (
  SELECT father_id AS id FROM wikitree.person UNION SELECT mother_id FROM wikitree.person
  UNION SELECT wt_father FROM wikitree.tree_private UNION SELECT wt_mother FROM wikitree.tree_private) q
WHERE q.id IS NOT NULL AND NOT ({_HERE.format("q.id")}) ORDER BY q.id
"""
MISSING_ANCESTORS_SQL = f"""
WITH RECURSIVE up(id) AS (
  SELECT {{person}}::int
  UNION
  SELECT q.id FROM up LEFT JOIN wikitree.person x ON x.id = up.id
  LEFT JOIN wikitree.tree_private t ON t.wt_id = up.id
  CROSS JOIN LATERAL (VALUES (coalesce(x.father_id, t.wt_father)), (coalesce(x.mother_id, t.wt_mother))) q(id)
  WHERE q.id IS NOT NULL)
SELECT id FROM up WHERE NOT ({_HERE.format("up.id")}) ORDER BY id
"""

# Private people who are on WikiTree, as someone signed in there could read them.
LIVING_IDS_SQL = "SELECT wt_id FROM wikitree.tree_private WHERE wt_id IS NOT NULL ORDER BY wt_id"

# How the fetching stands: counts, the refresh of everyone (the open one, else the latest),
# and people being fetched or whose last fetch failed.
FETCH_STATUS_SQL = """
SELECT jsonb_build_object(
  'people', (SELECT count(*) FROM wikitree.person),
  'refreshed_at', (SELECT max(finished_at) FROM wikitree.fetch_jobs WHERE kind = 'refresh' AND state = 'done'),
  'refresh', (SELECT to_jsonb(j) FROM wikitree.fetch_jobs j WHERE j.kind = 'refresh'
              ORDER BY j.job_id DESC LIMIT 1),
  'fetches', (SELECT coalesce(jsonb_agg(to_jsonb(j) ORDER BY j.job_id DESC), '[]'::jsonb) FROM (
      SELECT DISTINCT ON (lower(x.wikitree_id)) x.* FROM wikitree.fetch_jobs x
      WHERE x.kind = 'ancestors' ORDER BY lower(x.wikitree_id), x.job_id DESC) j
    WHERE j.state IN ('queued', 'running')
       OR (j.state = 'failed' AND j.reason = 'signed_in')
       OR (j.state = 'failed' AND EXISTS (SELECT 1 FROM wikitree.tree_private t
             WHERE lower(t.wikitree_id) = lower(j.wikitree_id) AND NOT t.is_living)))
)::text
"""

# One person: when their profile was last fetched, whether WikiTree has a parent for them who
# isn't here yet, and the latest fetch asked for under their ID.
PERSON_FETCH_SQL = """
SELECT jsonb_build_object(
  'fetched_at', p.fetched_at,
  'father_on_wikitree', coalesce(p.father_id IS NOT NULL AND f.id IS NULL, false),
  'mother_on_wikitree', coalesce(p.mother_id IS NOT NULL AND m.id IS NULL, false),
  'fetch', (SELECT to_jsonb(j) FROM wikitree.fetch_jobs j
            WHERE j.kind = 'ancestors' AND lower(j.wikitree_id) = lower({wikitree_id})
            ORDER BY j.job_id DESC LIMIT 1))::text
FROM (SELECT 1) one
LEFT JOIN wikitree.person p ON p.id = (SELECT min(x.id) FROM wikitree.person x WHERE x.wikitree_id = {wikitree_id})
LEFT JOIN wikitree.person f ON f.id = p.father_id
LEFT JOIN wikitree.person m ON m.id = p.mother_id
"""


class Person(NamedTuple):
    wikitree_id: str
    father: str            # WikiTree IDs, '' if none recorded
    mother: str
    given_names: str
    last_name_birth: str


class Tree(Protocol):
    def ancestry(self, ids: list[str]) -> list[Person]:
        """The given people (those in the tree) and all their recorded ancestors."""

    def existing(self, ids: list[str]) -> set[str]:
        """Which of these exact WikiTree IDs are in the tree."""

    def kits(self) -> list[dict]:
        """Every kit (dna.kit_list: kit_id, site, notes and the site's fields; ged_id None if
        not a GEDmatch kit), plus the person it belongs to: their `wikitree_id`, `first_name`,
        `surname`, `suffix`, `sex` and `tags` (labels)."""

    def match_segments(self, pairs: list[tuple[str, str]]) -> dict:
        """Stored matches and segments for these kit pairs, each with the `site` it is from and
        the date it was first stored (`checked`, YYYY-MM-DD)."""

    def kit_segments(self, kits: list[str] = ()) -> list[dict]:
        """Every comparison these kits are in, or all of them when none are named:
        {ref_1, ref_2, site, segment_id, chromosome, start_pos, end_pos, cm, total_cm},
        segment_id '' for a pair with no segments stored. That is a pair who share nothing
        when total_cm is 0, and a pair whose segments have not been downloaded otherwise."""

    def clear_reconstruction(self, kit_ids: list[int]) -> int:
        """Drop what these kits contributed to every reconstruction; how many rows went."""

    def save_reconstruction(self, min_cm: float, max_gens: int, rows: list[dict]) -> int:
        """Store assignments (ancestor, segment_id, base_kit_id, method, confidence, lines),
        making an ancestor's reconstruction if it has none; how many rows were stored."""

    def prune_reconstructions(self) -> int:
        """Remove reconstructions left with no segments; how many went."""

    def reconstruction_rows(self, ancestor: str = "") -> list[dict]:
        """Every stored assignment, or one ancestor's: the segment, how it was assigned, and
        the kits and person it came from."""

    def save_segment_sides(self, kit_ids: list[int], rows: list[dict],
                           conflicts: list[dict]) -> int:
        """Replace what these kits' segments were sorted into (dna.segment_sides and
        dna.side_conflicts) with this run's; how many rows were stored."""

    def segment_sides(self, kit_ids: list[int]) -> list[dict]:
        """Which copy each of these kits' shared segments sits on, with the segment and the
        match it came from."""

    def side_conflicts(self, kit_ids: list[int]) -> list[dict]:
        """Statements about these kits' segments that cannot all be true, with both segments
        and the people they came from."""

    def people(self, ids: list[str]) -> dict[str, tuple[bool, str]]:
        """{wikitree_id: (private, sex)} for the exact IDs that are in the tree (the WikiTree data or
        its private extension); sex is 'M', 'F' or ''."""

    def private_people(self) -> list[dict]:
        """Every row of tree_private, plus a `ged_ids` list of the kits placed on it."""

    def insert_private(self, row: dict[str, str]) -> None:
        """Add a private person (wikitree_id plus PRIVATE_FIELDS; '' means NULL)."""

    def update_private(self, wikitree_id: str, values: dict[str, str], clear: list[str]) -> bool:
        """Set the non-blank values and NULL the `clear` columns; False if no such person."""

    def link_kit(self, kit_id: int, wikitree_id: str) -> None:
        """Move a kit to a person (by WikiTree ID)."""

    def delete_kit(self, kit_id: int) -> bool:
        """Remove a kit and its site row; False if there was none."""

    def rename_private(self, old: str, new: str) -> tuple[int, int]:
        """Change a private person's ID everywhere: (people, children) changed."""

    def delete_private(self, wikitree_id: str) -> bool:
        """Remove a private person; False if there was none."""

    def parent_overrides(self) -> list[dict]:
        """Every row of tree_parent_overrides, with in_wikitree and WikiTree's own parents
        (wikitree_father, wikitree_mother)."""

    def set_parent_override(self, wikitree_id: str, father: str, mother: str, note: str) -> None:
        """Add or replace a person's override ('' = none for that parent; '' note keeps the
        stored one)."""

    def delete_parent_override(self, wikitree_id: str) -> bool:
        """Remove a person's override; False if there was none."""

    def set_person_notes(self, wikitree_id: str, notes: str) -> None:
        """Add or replace the notes on someone in the WikiTree data (by exact WikiTree ID)."""

    def delete_person_notes(self, wikitree_id: str) -> bool:
        """Remove the notes on someone in the WikiTree data; False if there were none."""

    def person(self, wikitree_id: str) -> dict | None:
        """One person by exact WikiTree ID (private people first, then the WikiTree data), with a
        `children` list of WikiTree IDs; None if not in the tree."""

    def kit_matches(self, kit: str) -> list[dict]:
        """Every stored comparison with this kit (named as the API names it): {other,
        total_cm, site, checked (date first stored), segs: [[chr, start, end, cM, snps], ...]}."""

    def settled_pairs(self, ged_ids: list[str]) -> set[tuple[str, str]]:
        """Pairs (kit1 < kit2) among these kits with segments stored or a total of 0 (nothing shared)."""

    def insert_kit(self, wikitree_id: str, site: str, values: dict[str, str]) -> int:
        """Add a kit of `site` ('' = not recorded) to the person with this exact WikiTree ID,
        with that site's fields (KIT_FIELDS; '' means NULL or the default); returns its kit_id."""

    def update_kit(self, kit_id: int, site: str, values: dict[str, str], clear: list[str]) -> bool:
        """Set the non-blank values and clear the `clear` fields of a kit of `site`; False if
        there is no such kit."""

    def add_person_tags(self, wikitree_id: str, tags: list[str]) -> None:
        """Tag the person with this exact WikiTree ID, creating any new labels."""

    def remove_person_tags(self, wikitree_id: str, tags: list[str]) -> None:
        """Take these labels off the person (case-insensitive)."""

    def person_tags(self, wikitree_id: str) -> list[str]:
        """The labels on the person with this exact WikiTree ID."""

    def tags(self) -> list[tuple[str, int]]:
        """Every label in dna.tags, alphabetically (ignoring case), with how many people carry it."""

    def people_details(self, ids: list[str]) -> list[dict]:
        """Summary rows (private people first, then the WikiTree data; parents with overrides applied)
        for the exact WikiTree IDs found."""

    def search_people(self, q: dict) -> list[dict]:
        """People in the WikiTree data or the private tree by surname (`surname`, ending in * for a
        prefix), with optional `given`, `born_from`, `born_to`, `place`; at most `limit`."""

    def merge_extras(self, duplicate: str, survivor: str) -> dict:
        """{duplicate: {...}, survivor: {...}, cross_matches: [...]} as MERGE_EXTRAS_SQL."""

    def merge_people(self, duplicate: str, survivor: str, choices: dict) -> dict:
        """Carry out a merge (dna.merge_people) and return its summary."""

    def merges(self, wikitree_id: str = "") -> list[dict]:
        """Past merges, newest first; only those involving wikitree_id if given."""


    def changes(self, limit: int = 100) -> list[dict]:
        """Changes made in the app, newest first, as CHANGES_SQL."""

    def undo_change(self, change_id: str, again: bool = False) -> dict:
        """Undo a change, or do an undone one again: the answer of dna.undo_change."""

    def add_fetch_job(self, wikitree_id: str | None, reason: str) -> dict:
        """Queue a fetch from WikiTree of a person's ancestors, or (None) of everyone; one
        already waiting is brought forward. The job (a row of wikitree.fetch_jobs)."""

    def requeue_fetch_jobs(self) -> None:
        """Put jobs that were cut off while running back in the queue."""

    def queue_new_standins(self) -> None:
        """Queue the stand-ins WikiTree hasn't been asked about yet."""

    def next_fetch_job(self, only_people: bool = False) -> dict | None:
        """Take the next job that is due (it is now running); None if there is none.
        `only_people`: not a refresh of everyone."""

    def update_fetch_job(self, job_id: int, state: str, progress: dict, message: str = "",
                         wait_minutes: int = 0) -> None:
        """Record how a job stands. `progress`: total, done, added, changed, and whether anyone
        was saved in this try (then its count of failed tries starts over)."""

    def save_profiles(self, profiles: list[dict], moved: dict, asked: dict) -> dict:
        """Save profiles from WikiTree (wikitree.save_people): {added, changed, new_parents}."""

    def wikitree_ids(self, before: str = "", person: int | None = None) -> list[int]:
        """The numeric WikiTree ID of everyone in wikitree.person, or of this person and their
        ancestors there; `before`: only of those last fetched before that moment."""

    def living_ids(self) -> list[int]:
        """The numeric WikiTree ID of every private person who came from there."""

    def missing_parents(self, person: int | None = None) -> list[int]:
        """Numeric IDs of parents that WikiTree has and wikitree.person doesn't: of this person
        and their ancestors, or of everyone."""

    def fetch_status(self) -> dict:
        """How the fetching stands, as FETCH_STATUS_SQL."""

    def person_fetch(self, wikitree_id: str) -> dict:
        """How it stands for one exact WikiTree ID, as PERSON_FETCH_SQL."""


class TreeUnavailable(RuntimeError):
    """The database could not be queried (container stopped, bad credentials, ...)."""


class _Base:
    def _rows(self, sql: str, params: dict[str, str]) -> list[list[str]]:
        raise NotImplementedError

    def script(self, sql: str) -> str:
        """Run a whole SQL script (one transaction) and return its output."""
        raise NotImplementedError

    def ancestry(self, ids):
        if not ids:
            return []
        return [Person(*r) for r in self._rows(ANCESTRY_SQL, {"ids": ",".join(ids)})]

    def existing(self, ids):
        if not ids:
            return set()
        return {r[0] for r in self._rows(EXISTING_SQL, {"ids": ",".join(ids)})}

    def kits(self):
        rows = self._rows(KITS_SQL, {})
        return json.loads(rows[0][0]) if rows else []

    KIT_SEGMENT_COLUMNS = ("ref_1", "ref_2", "site", "segment_id", "chromosome",
                           "start_pos", "end_pos", "cm", "total_cm")

    def kit_segments(self, kits=()):
        """No kits means every comparison there is (the table is small, and a reconstruction
        needs the matches' comparisons with each other as well as with the tester)."""
        rows = self._rows(KIT_SEGMENTS_SQL, {"kits": ",".join(kits)})
        return [dict(zip(self.KIT_SEGMENT_COLUMNS, r)) for r in rows]

    def clear_reconstruction(self, kit_ids):
        if not kit_ids:
            return 0
        return len(self._rows(CLEAR_RECONSTRUCTION_SQL,
                              {"kits": ",".join(str(k) for k in kit_ids)}))

    def save_reconstruction(self, min_cm, max_gens, rows):
        if not rows:
            return 0
        payload = json.dumps({"min_cm": min_cm, "max_gens": max_gens, "rows": rows})
        [[stored]] = self._rows(SAVE_RECONSTRUCTION_SQL, {"payload": payload})
        return int(stored)

    def prune_reconstructions(self):
        return len(self._rows(PRUNE_RECONSTRUCTIONS_SQL, {}))

    RECONSTRUCTION_COLUMNS = ("ancestor", "built_at", "min_cm", "segment_id", "chromosome",
                              "start_pos", "end_pos", "cm", "method", "confidence", "lines",
                              "copy", "reference_kit", "base_kit", "match_kit",
                              "match_person", "site")

    def reconstruction_rows(self, ancestor=""):
        rows = self._rows(RECONSTRUCTION_ROWS_SQL, {"ancestor": ancestor})
        return [dict(zip(self.RECONSTRUCTION_COLUMNS, r)) for r in rows]

    SEGMENT_SIDE_COLUMNS = ("chromosome", "start_pos", "end_pos", "cm", "match_person",
                            "match_kit", "cluster", "side", "strength", "firm_links",
                            "soft_links", "base_kit", "site", "segment_id")
    SIDE_CONFLICT_COLUMNS = ("chromosome", "start_pos", "end_pos", "overlap_cm", "person_a",
                             "person_b", "kit_a", "kit_b", "says", "against", "base_kit")

    def save_segment_sides(self, kit_ids, rows, conflicts):
        kits = ",".join(str(k) for k in kit_ids)
        if not kits:
            return 0
        self._rows(CLEAR_SEGMENT_SIDES_SQL, {"kits": kits})
        self._rows(CLEAR_SIDE_CONFLICTS_SQL, {"kits": kits})
        if not rows and not conflicts:
            return 0
        payload = json.dumps({"rows": rows, "conflicts": conflicts})
        [[stored]] = self._rows(SAVE_SEGMENT_SIDES_SQL, {"payload": payload})
        return int(stored)

    def segment_sides(self, kit_ids):
        if not kit_ids:
            return []
        rows = self._rows(SEGMENT_SIDES_SQL, {"kits": ",".join(str(k) for k in kit_ids)})
        return [dict(zip(self.SEGMENT_SIDE_COLUMNS, r)) for r in rows]

    def side_conflicts(self, kit_ids):
        if not kit_ids:
            return []
        rows = self._rows(SIDE_CONFLICTS_SQL, {"kits": ",".join(str(k) for k in kit_ids)})
        return [dict(zip(self.SIDE_CONFLICT_COLUMNS, r)) for r in rows]

    def people(self, ids):
        if not ids:
            return {}
        return {w: (priv == "true", sex)
                for w, priv, sex in self._rows(PEOPLE_SQL, {"ids": ",".join(ids)})}

    def private_people(self):
        rows = self._rows(PRIVATE_SQL, {})
        return json.loads(rows[0][0]) if rows else []

    def insert_private(self, row):
        self._rows(INSERT_PRIVATE_SQL, {"wikitree_id": row["wikitree_id"]}
                   | {f: row.get(f) or "" for f in PRIVATE_FIELDS})

    def update_private(self, wikitree_id, values, clear):
        return bool(self._rows(UPDATE_PRIVATE_SQL,
                               {"wikitree_id": wikitree_id, "clear": ",".join(clear)}
                               | {f: values.get(f) or "" for f in PRIVATE_FIELDS}))

    def link_kit(self, kit_id, wikitree_id):
        self._rows(LINK_KIT_SQL, {"kit_id": str(kit_id), "wikitree_id": wikitree_id})

    def delete_kit(self, kit_id):
        return bool(self._rows(DELETE_KIT_SQL, {"kit_id": str(kit_id)}))

    def rename_private(self, old, new):
        [row] = self._rows(RENAME_PRIVATE_SQL, {"old": old, "new": new})
        return tuple(int(x) for x in row)

    def delete_private(self, wikitree_id):
        return bool(self._rows(DELETE_PRIVATE_SQL, {"wikitree_id": wikitree_id}))

    def parent_overrides(self):
        rows = self._rows(OVERRIDES_SQL, {})
        return json.loads(rows[0][0]) if rows else []

    def set_parent_override(self, wikitree_id, father, mother, note):
        self._rows(SET_OVERRIDE_SQL, {"wikitree_id": wikitree_id, "father": father or "",
                                      "mother": mother or "", "note": note or ""})

    def delete_parent_override(self, wikitree_id):
        return bool(self._rows(DELETE_OVERRIDE_SQL, {"wikitree_id": wikitree_id}))

    def set_person_notes(self, wikitree_id, notes):
        self._rows(SET_NOTES_SQL, {"wikitree_id": wikitree_id, "notes": notes})

    def delete_person_notes(self, wikitree_id):
        return bool(self._rows(DELETE_NOTES_SQL, {"wikitree_id": wikitree_id}))

    def person(self, wikitree_id):
        rows = self._rows(PERSON_SQL, {"wikitree_id": wikitree_id})
        if not rows:
            return None
        p = json.loads(rows[0][0])
        p["children"] = [r[0] for r in self._rows(CHILDREN_SQL, {"wikitree_id": p["wikitree_id"]})]
        return p

    def kit_matches(self, kit):
        rows = self._rows(KIT_MATCHES_SQL, {"kit": kit})
        return json.loads(rows[0][0]) if rows else []

    def settled_pairs(self, ged_ids):
        if len(ged_ids) < 2:
            return set()
        return {(a, b) for a, b in self._rows(SETTLED_PAIRS_SQL, {"ids": ",".join(ged_ids)})}

    def insert_kit(self, wikitree_id, site, values):
        [[kit_id]] = self._rows(insert_kit_sql(site), {"wikitree_id": wikitree_id}
                                | {f: values.get(f) or "" for f in KIT_FIELDS})
        return int(kit_id)

    def update_kit(self, kit_id, site, values, clear):
        return bool(self._rows(update_kit_sql(site), {"kit_id": str(kit_id), "clear": ",".join(clear)}
                               | {f: values.get(f) or "" for f in KIT_FIELDS}))

    def add_person_tags(self, wikitree_id, tags):
        if tags:
            self._rows(ADD_PERSON_TAGS_SQL, {"wikitree_id": wikitree_id, "tags": ";".join(tags)})

    def remove_person_tags(self, wikitree_id, tags):
        if tags:
            self._rows(REMOVE_PERSON_TAGS_SQL, {"wikitree_id": wikitree_id, "tags": ";".join(tags)})

    def person_tags(self, wikitree_id):
        return [r[0] for r in self._rows(PERSON_TAGS_SQL, {"wikitree_id": wikitree_id})]

    def tags(self):
        return [(label, int(n)) for label, n in self._rows(TAGS_SQL, {})]

    def people_details(self, ids):
        if not ids:
            return []
        rows = self._rows(PEOPLE_DETAILS_SQL, {"ids": ",".join(ids)})
        return json.loads(rows[0][0]) if rows else []

    def search_people(self, q):
        s = q["surname"].strip().lower()
        prefix = s.endswith("*")
        s = s.rstrip("*")
        esc = s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        params = {"lim": str(q.get("limit") or 200)}
        params |= {"s_like": esc + "%"} if prefix else {"s": s}
        given = (q.get("given") or "").strip().lower()
        if given:
            g = given.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            params |= {"given1": g + "%", "given2": "% " + g + "%"}
        for k in ("born_from", "born_to"):
            if q.get(k):
                params[k] = str(q[k])
        place = (q.get("place") or "").strip()
        if place:
            params["place"] = "%" + place.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        sql = search_sql(prefix, bool(given), bool(q.get("born_from")), bool(q.get("born_to")), bool(place))
        rows = self._rows(sql, params)
        return json.loads(rows[0][0]) if rows else []

    def match_segments(self, pairs):
        """{(kit1, kit2): {"total_cm": float, "segs": [[chr, start, end, cM], ...]}} for the
        pairs (kit1 < kit2) that have a dna.matches row."""
        if not pairs:
            return {}
        rows = self._rows(MATCH_SEGMENTS_SQL, {"pairs": ",".join(f"{a} {b}" for a, b in pairs)})
        return {tuple(sorted((a, b))): {"total_cm": float(total), "site": site,
                                        "segs": json.loads(segs), "checked": checked}
                for a, b, total, site, segs, checked in rows}


    def merge_extras(self, duplicate, survivor):
        rows = self._rows(MERGE_EXTRAS_SQL, {"duplicate": duplicate, "survivor": survivor})
        return json.loads(rows[0][0])

    def merge_people(self, duplicate, survivor, choices):
        rows = self._rows(MERGE_SQL, {"duplicate": duplicate, "survivor": survivor,
                                      "choices": json.dumps(choices)})
        return json.loads(rows[0][0])

    def merges(self, wikitree_id=""):
        rows = self._rows(MERGES_SQL, {"wikitree_id": wikitree_id})
        return json.loads(rows[0][0]) if rows else []


    def changes(self, limit=100):
        return json.loads(self._rows(CHANGES_SQL, {"limit": str(limit)})[0][0])

    def undo_change(self, change_id, again=False):
        return json.loads(self._rows(UNDO_CHANGE_SQL, {"change_id": change_id, "again": "yes" if again else ""})[0][0])

    def add_fetch_job(self, wikitree_id, reason):
        params = {"wikitree_id": wikitree_id or "", "reason": reason}
        rows = self._rows(ADD_FETCH_JOB_SQL, params) or self._rows(ADD_FETCH_JOB_SQL, params)
        return json.loads(rows[0][0])       # (twice: the job it ran into may just have finished)

    def requeue_fetch_jobs(self):
        self._rows(REQUEUE_FETCH_JOBS_SQL, {})

    def queue_new_standins(self):
        self._rows(QUEUE_NEW_STANDINS_SQL, {})

    def next_fetch_job(self, only_people=False):
        rows = self._rows(NEXT_FETCH_JOB_SQL, {"only_people": "yes" if only_people else ""})
        return json.loads(rows[0][0]) if rows else None

    def update_fetch_job(self, job_id, state, progress, message="", wait_minutes=0):
        self._rows(UPDATE_FETCH_JOB_SQL, {
            "job_id": str(job_id), "state": state, "message": message, "minutes": str(wait_minutes),
            "total": "" if progress["total"] is None else str(progress["total"]),
            "done": str(progress["done"]), "added": str(progress["added"]),
            "changed": str(progress["changed"]), "saved": "yes" if progress.get("saved") else ""})

    def save_profiles(self, profiles, moved, asked):
        rows = self._rows(SAVE_PROFILES_SQL, {"profiles": json.dumps(profiles), "moved": json.dumps(moved),
                                              "asked": json.dumps(asked)})
        if moved:
            self._rows(RELINK_PARENTS_SQL, {"moved": json.dumps(moved)})
        return json.loads(rows[0][0])

    def wikitree_ids(self, before="", person=None):
        rows = (self._rows(WIKITREE_IDS_SQL, {"before": before}) if person is None
                else self._rows(LINE_IDS_SQL, {"before": before, "person": str(person)}))
        return [int(r[0]) for r in rows]

    def living_ids(self):
        return [int(r[0]) for r in self._rows(LIVING_IDS_SQL, {})]

    def missing_parents(self, person=None):
        rows = (self._rows(MISSING_PARENTS_SQL, {}) if person is None
                else self._rows(MISSING_ANCESTORS_SQL, {"person": str(person)}))
        return [int(r[0]) for r in rows]

    def fetch_status(self):
        return json.loads(self._rows(FETCH_STATUS_SQL, {})[0][0])

    def person_fetch(self, wikitree_id):
        return json.loads(self._rows(PERSON_FETCH_SQL, {"wikitree_id": wikitree_id})[0][0])


class DockerPsqlTree(_Base):
    def __init__(self, s: Settings):
        self.cmd = ["docker", "exec", "-i", "-e", "PGCLIENTENCODING=UTF8", s.db_container,
                    "psql", "-U", s.db_user, "-d", s.db_name, "-At", "-F", "\t", "-v", "ON_ERROR_STOP=1"]

    def _run(self, cmd, sql):
        try:
            res = subprocess.run(cmd, input=sql.encode(), capture_output=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise TreeUnavailable(str(e)) from e
        if res.returncode:
            raise TreeUnavailable(res.stderr.decode("utf-8", "replace").strip())
        return res.stdout.decode("utf-8")

    @staticmethod
    def _set_line(name, value):
        """A psql `\\set` line giving `name` the exact text `value`. Inside a single-quoted
        meta-command argument psql reads `''` as a quote and backslash escapes like C, so
        doubling backslashes and quotes and writing line breaks as \\n round-trips any text."""
        v = str(value).replace("\\", "\\\\").replace("'", "''").replace("\n", "\\n").replace("\r", "\\r")
        return f"\\set {name} '{v}'\n"

    def _rows(self, sql, params):
        # Values go in as psql variables, quoted by psql itself (:'name'). They are set on
        # stdin, not with -v on the command line: a long value (every kit pair, for
        # triangulation) overflows Windows' 32k command-line limit (WinError 206).
        sets = "".join(self._set_line(k, v) for k, v in params.items())
        name = ""
        if change := CHANGE.get():
            named = {"change_id": change[0], "label": change[1]}
            # \\gset takes the answer, so that it isn't among the rows
            name = ("".join(self._set_line(f"named_{k}", v) for k, v in named.items())
                    + NAME_CHANGE_SQL.format(**{k: f":'named_{k}'" for k in named}) + " \\gset named_\n")
        out = self._run(self.cmd, name + sets + sql.format(**{k: f":'{k}'" for k in params}))
        return [line.split("\t") for line in out.splitlines() if line]

    def script(self, sql):
        return self._run(self.cmd + ["-1", "-q"], sql)


class PsycopgTree(_Base):
    def __init__(self, s: Settings):
        self.url = s.database_url

    def _connect(self):
        import psycopg
        try:
            return psycopg.connect(self.url, connect_timeout=5)
        except psycopg.OperationalError as e:
            raise TreeUnavailable(str(e)) from e

    def _rows(self, sql, params):
        with self._connect() as c:
            if change := CHANGE.get():
                c.execute(NAME_CHANGE_SQL.format(change_id="%s", label="%s"), change)
            cur = c.execute(sql.format(**{k: f"%({k})s" for k in params}), params)
            return [[str(x) for x in r] for r in cur.fetchall()]

    def script(self, sql):
        with self._connect() as c:
            c.execute(sql)
        return ""


def make_tree(s: Settings) -> Tree:
    return PsycopgTree(s) if s.database_url else DockerPsqlTree(s)
