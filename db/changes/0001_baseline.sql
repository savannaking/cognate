--liquibase formatted sql

-- The whole starting schema: the tree (wikitree) and the DNA kits (dna).

--changeset baseline:0001-1-schemas splitStatements:false stripComments:false
--comment: Schemas, the search_path, extensions and types

-- A new database has an empty public schema; here the tree lives in wikitree instead.
DROP SCHEMA IF EXISTS public;

-- Unqualified names (dna-api, tree-app) resolve in wikitree.
DO $$ BEGIN
    EXECUTE format('ALTER DATABASE %I SET search_path = wikitree', current_database());
END $$;

-- schema: dna
CREATE SCHEMA dna;

-- schema: wikitree
CREATE SCHEMA wikitree;

-- comment: SCHEMA wikitree
COMMENT ON SCHEMA wikitree IS 'People: the WikiTree data, the private people and the parent overrides';

-- extension: pg_trgm
CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA wikitree;

-- comment: EXTENSION pg_trgm
COMMENT ON EXTENSION pg_trgm IS 'text similarity measurement and index searching based on trigrams';

-- type: wikitree.date_precision
CREATE TYPE wikitree.date_precision AS ENUM (
    'year',
    'month',
    'day'
);

-- type: wikitree.date_qualifier
CREATE TYPE wikitree.date_qualifier AS ENUM (
    'about',
    'before',
    'after'
);

--changeset baseline:0001-2-functions splitStatements:false stripComments:false
--comment: Functions (bodies are not checked until the tables exist)

SET LOCAL check_function_bodies = false;

-- function: dna.ancestor_categories_check_person()
CREATE FUNCTION dna.ancestor_categories_check_person() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF NEW.person_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM wikitree.person WHERE id = NEW.person_id) THEN
        RAISE EXCEPTION 'category %: person_id % is not in the WikiTree data', NEW.category_id, NEW.person_id;
    END IF;
    RETURN NEW;
END $$;

-- function: dna.kit_ref(integer)
CREATE FUNCTION dna.kit_ref(kit integer) RETURNS text
    LANGUAGE sql STABLE
    AS $$
SELECT coalesce((SELECT g.ged_id FROM dna.kits_gedmatch g WHERE g.kit_id = kit), kit::text)
$$;

-- function: dna.kits_check_person()
CREATE FUNCTION dna.kits_check_person() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF NEW.person_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM wikitree.person WHERE id = NEW.person_id) THEN
        RAISE EXCEPTION 'kit %: person_id % is not in the WikiTree data',
            NEW.kit_id, NEW.person_id;
    END IF;
    RETURN NEW;
END $$;

-- function: dna.kits_other_check()
CREATE FUNCTION dna.kits_other_check() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF (SELECT site FROM dna.kits WHERE kit_id = NEW.kit_id) IS NOT NULL THEN
        RAISE EXCEPTION 'kit %: kits_other is for kits whose site is not recorded', NEW.kit_id;
    END IF;
    RETURN NEW;
END $$;

-- function: dna.matches_one_site()
CREATE FUNCTION dna.matches_one_site() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    s1 text;
    s2 text;
BEGIN
    SELECT site INTO s1 FROM dna.kits WHERE kit_id = NEW.kit_id_1;
    SELECT site INTO s2 FROM dna.kits WHERE kit_id = NEW.kit_id_2;
    IF s1 IS NULL OR s2 IS NULL THEN
        RAISE EXCEPTION 'kits % and %: a comparison needs both kits on a site that stores '
                        'segments (GEDmatch or MyHeritage)', NEW.kit_id_1, NEW.kit_id_2;
    END IF;
    IF s1 <> s2 THEN
        RAISE EXCEPTION 'kits % (%) and % (%) are on different sites, so they were not '
                        'compared with each other', NEW.kit_id_1, s1, NEW.kit_id_2, s2;
    END IF;
    RETURN NEW;
END $$;

-- function: dna.matches_total()
CREATE FUNCTION dna.matches_total() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    t numeric := dna.segment_total(NEW.match_id);
BEGIN
    IF t IS NOT NULL THEN
        NEW.total_cm := t;
    END IF;
    RETURN NEW;
END $$;

-- function: dna.person_ref(text)
CREATE FUNCTION dna.person_ref(wt text, OUT person_id integer, OUT private_id integer) RETURNS record
    LANGUAGE plpgsql STABLE
    AS $$
BEGIN
    SELECT t.id INTO private_id FROM wikitree.tree_private t WHERE t.wikitree_id = wt;
    IF private_id IS NULL THEN
        SELECT min(p.id) INTO person_id FROM wikitree.person p WHERE p.wikitree_id = wt;
        IF person_id IS NULL THEN
            RAISE EXCEPTION '% is not in the WikiTree data or the private people', coalesce(wt, '(no WikiTree ID)');
        END IF;
    END IF;
END $$;

-- function: dna.person_tags_check_person()
CREATE FUNCTION dna.person_tags_check_person() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF NEW.person_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM wikitree.person WHERE id = NEW.person_id) THEN
        RAISE EXCEPTION 'tag: person_id % is not in the WikiTree data', NEW.person_id;
    END IF;
    RETURN NEW;
END $$;

-- function: dna.place_kit(integer, text)
CREATE FUNCTION dna.place_kit(kit integer, wt text) RETURNS void
    LANGUAGE plpgsql
    AS $$
DECLARE
    r record;
    old record;
BEGIN
    IF wt IS NULL THEN
        RAISE EXCEPTION 'kit %: a kit always belongs to a person', kit;
    END IF;
    r := dna.person_ref(wt);
    SELECT person_id, private_id INTO old FROM dna.kits WHERE kit_id = kit;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'no kit %', kit;
    END IF;
    UPDATE dna.kits SET person_id = r.person_id, private_id = r.private_id WHERE kit_id = kit;
    INSERT INTO dna.person_tags (tag_id, person_id, private_id)
    SELECT tag_id, r.person_id, r.private_id FROM dna.person_tags
     WHERE person_id IS NOT DISTINCT FROM old.person_id AND private_id IS NOT DISTINCT FROM old.private_id
    ON CONFLICT DO NOTHING;
END $$;

-- function: dna.segment_total(integer)
CREATE FUNCTION dna.segment_total(m integer) RETURNS numeric
    LANGUAGE sql STABLE
    AS $$
WITH s AS (SELECT chromosome, start_pos, end_pos, cm FROM dna.segments WHERE match_id = m),
o AS (SELECT *, max(end_pos) OVER (PARTITION BY chromosome ORDER BY start_pos, end_pos
                                   ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS prev_end
      FROM s),
g AS (SELECT *, sum(CASE WHEN prev_end IS NULL OR start_pos > prev_end THEN 1 ELSE 0 END)
                  OVER (PARTITION BY chromosome ORDER BY start_pos, end_pos
                        ROWS UNBOUNDED PRECEDING) AS island
      FROM o),
i AS (SELECT chromosome, max(cm) AS cm FROM g GROUP BY chromosome, island)
SELECT CASE WHEN EXISTS (SELECT 1 FROM s)
            THEN coalesce(sum(cm) FILTER (WHERE chromosome <> 23), 0) END
FROM i
$$;

-- function: dna.segments_touch_match()
CREATE FUNCTION dna.segments_touch_match() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        UPDATE dna.matches SET total_cm = total_cm WHERE match_id = OLD.match_id;
    END IF;
    IF TG_OP <> 'DELETE' AND (TG_OP = 'INSERT' OR NEW.match_id <> OLD.match_id) THEN
        UPDATE dna.matches SET total_cm = total_cm WHERE match_id = NEW.match_id;
    END IF;
    RETURN NULL;
END $$;

-- function: dna.touch_updated_at()
CREATE FUNCTION dna.touch_updated_at() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END $$;

-- function: wikitree.tree_ancestry(text[])
CREATE FUNCTION wikitree.tree_ancestry(ids text[]) RETURNS TABLE(id bigint, wikitree_id text, given_names text, last_name_birth text, gender text, birth_year integer, birth_place text, father text, mother text, private boolean)
    LANGUAGE sql STABLE
    AS $$
    WITH RECURSIVE priv AS MATERIALIZED (
        SELECT 2000000000 + t.id AS id, t.wikitree_id, t.given_names, t.last_name_birth,
               t.gender, t.birth_year, t.father, t.mother, wikitree.tree_id(t.father) AS fid,
               wikitree.tree_id(t.mother) AS mid
        FROM wikitree.tree_private t
    ), ov AS MATERIALIZED (
        SELECT o.person_id::bigint AS id, o.father, o.mother,
               wikitree.tree_id(o.father) AS fid, wikitree.tree_id(o.mother) AS mid
        FROM wikitree.tree_parent_overrides o
    ), a(id) AS (
        SELECT wikitree.tree_id(x) FROM unnest(ids) x WHERE wikitree.tree_id(x) IS NOT NULL
        UNION
        SELECT x.pid FROM a
        LEFT JOIN wikitree.person p ON p.id = a.id
        LEFT JOIN priv ON priv.id = a.id
        LEFT JOIN ov ON ov.id = a.id
        CROSS JOIN LATERAL (VALUES (coalesce(priv.fid, ov.fid, p.father_id)),
                                   (coalesce(priv.mid, ov.mid, p.mother_id))) x(pid)
        WHERE x.pid IS NOT NULL
    )
    SELECT a.id, t.wikitree_id, t.given_names, t.last_name_birth, t.gender::text,
           t.birth_year::int, NULL::text, t.father, t.mother, true
    FROM a JOIN priv t ON t.id = a.id
    UNION ALL
    SELECT a.id, p.wikitree_id, p.given_names, p.last_name_birth, p.gender::text,
           extract(year FROM p.birth_date)::int, p.birth_place,
           coalesce(ov.father, f.wikitree_id), coalesce(ov.mother, m.wikitree_id), false
    FROM a JOIN wikitree.person p ON p.id = a.id
    LEFT JOIN wikitree.person f ON f.id = p.father_id
    LEFT JOIN wikitree.person m ON m.id = p.mother_id
    LEFT JOIN ov ON ov.id = a.id
$$;

-- function: wikitree.tree_children(text)
CREATE FUNCTION wikitree.tree_children(wt text) RETURNS TABLE(wikitree_id text, gender text, role text)
    LANGUAGE sql STABLE
    AS $$
    SELECT t.wikitree_id, t.gender::text, 'father' FROM wikitree.tree_private t WHERE t.father = wt
    UNION ALL
    SELECT t.wikitree_id, t.gender::text, 'mother' FROM wikitree.tree_private t WHERE t.mother = wt
    UNION ALL
    SELECT c.wikitree_id, c.gender::text, 'father' FROM wikitree.person p
    JOIN wikitree.person c ON c.father_id = p.id
    WHERE p.wikitree_id = wt
      AND NOT EXISTS (SELECT 1 FROM wikitree.tree_private t WHERE t.wikitree_id = c.wikitree_id)
      AND NOT EXISTS (SELECT 1 FROM wikitree.tree_parent_overrides o
                      WHERE o.person_id = c.id AND o.father IS NOT NULL)
    UNION ALL
    SELECT c.wikitree_id, c.gender::text, 'mother' FROM wikitree.person p
    JOIN wikitree.person c ON c.mother_id = p.id
    WHERE p.wikitree_id = wt
      AND NOT EXISTS (SELECT 1 FROM wikitree.tree_private t WHERE t.wikitree_id = c.wikitree_id)
      AND NOT EXISTS (SELECT 1 FROM wikitree.tree_parent_overrides o
                      WHERE o.person_id = c.id AND o.mother IS NOT NULL)
    UNION ALL
    -- children given this parent by an override (over whatever the WikiTree data says)
    SELECT c.wikitree_id, c.gender::text, CASE WHEN o.father = wt THEN 'father' ELSE 'mother' END
    FROM wikitree.tree_parent_overrides o JOIN wikitree.person c ON c.id = o.person_id
    WHERE wt IN (o.father, o.mother)
      AND NOT EXISTS (SELECT 1 FROM wikitree.tree_private t WHERE t.wikitree_id = c.wikitree_id)
$$;

-- function: wikitree.tree_descendants(text[])
CREATE FUNCTION wikitree.tree_descendants(ids text[]) RETURNS TABLE(wikitree_id text, gen integer)
    LANGUAGE sql STABLE
    AS $$
    WITH RECURSIVE d(wt, gen) AS (
        SELECT unnest(ids), 0
        UNION
        SELECT c.wikitree_id, d.gen + 1 FROM d CROSS JOIN LATERAL wikitree.tree_children(d.wt) c
        WHERE d.gen < 40               -- a loop in the data cannot run forever
    )
    SELECT wt, min(gen) FROM d GROUP BY wt
$$;

-- function: wikitree.tree_id(text)
CREATE FUNCTION wikitree.tree_id(wt text) RETURNS bigint
    LANGUAGE sql STABLE
    AS $$
    SELECT coalesce((SELECT 2000000000 + t.id FROM wikitree.tree_private t WHERE t.wikitree_id = wt),
                    (SELECT min(p.id) FROM wikitree.person p WHERE p.wikitree_id = wt))
$$;

-- function: wikitree.tree_parent_overrides_check()
CREATE FUNCTION wikitree.tree_parent_overrides_check() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    w text;
BEGIN
    SELECT p.wikitree_id INTO w FROM wikitree.person p WHERE p.id = NEW.person_id;
    IF w IS NULL THEN
        RAISE EXCEPTION 'parent override: person_id % is not in the WikiTree data', NEW.person_id;
    END IF;
    NEW.wikitree_id := w;
    RETURN NEW;
END $$;

-- function: wikitree.tree_person(text)
CREATE FUNCTION wikitree.tree_person(wt text) RETURNS TABLE(id bigint, wikitree_id text, given_names text, last_name_birth text, gender text, birth_year integer, birth_place text, father text, mother text, private boolean)
    LANGUAGE sql STABLE
    AS $$
    SELECT 2000000000 + t.id, t.wikitree_id, t.given_names, t.last_name_birth, t.gender::text,
           t.birth_year::int, NULL::text, t.father, t.mother, true
    FROM wikitree.tree_private t WHERE t.wikitree_id = wt
    UNION ALL
    SELECT p.id, p.wikitree_id, p.given_names, p.last_name_birth, p.gender::text,
           extract(year FROM p.birth_date)::int, p.birth_place,
           coalesce(o.father, f.wikitree_id), coalesce(o.mother, m.wikitree_id), false
    FROM wikitree.person p
    LEFT JOIN wikitree.person f ON f.id = p.father_id
    LEFT JOIN wikitree.person m ON m.id = p.mother_id
    LEFT JOIN wikitree.tree_parent_overrides o ON o.person_id = p.id
    WHERE p.wikitree_id = wt
      AND NOT EXISTS (SELECT 1 FROM wikitree.tree_private t WHERE t.wikitree_id = wt)
$$;

-- function: wikitree.tree_private_touch()
CREATE FUNCTION wikitree.tree_private_touch() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END $$;

-- function: wikitree.tree_wikitree_id(integer, integer)
CREATE FUNCTION wikitree.tree_wikitree_id(person_id integer, private_id integer) RETURNS text
    LANGUAGE sql STABLE
    AS $$
    SELECT coalesce((SELECT t.wikitree_id FROM wikitree.tree_private t WHERE t.id = private_id),
                    (SELECT p.wikitree_id FROM wikitree.person p WHERE p.id = person_id))
$$;

-- function: wikitree.wt_date_parse(text)
CREATE FUNCTION wikitree.wt_date_parse(v text, OUT d date, OUT p wikitree.date_precision) RETURNS record
    LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE
    AS $_$
DECLARE y int; m int; dd int;
BEGIN
  IF v IS NULL OR v !~ '^\d{4}(\d{4})?$' THEN RETURN; END IF;
  y := substr(v,1,4)::int;
  IF y = 0 THEN RETURN; END IF;
  IF length(v) = 4 THEN d := make_date(y,1,1); p := 'year'; RETURN; END IF;
  m := substr(v,5,2)::int; dd := substr(v,7,2)::int;
  IF m NOT BETWEEN 1 AND 12 THEN d := make_date(y,1,1); p := 'year'; RETURN; END IF;
  IF dd = 0 OR dd > extract(day FROM (make_date(y,m,1) + interval '1 month - 1 day'))::int THEN
    d := make_date(y,m,1); p := 'month'; RETURN;
  END IF;
  d := make_date(y,m,dd); p := 'day';
END $_$;

-- function: wikitree.wt_date_precision(text)
CREATE FUNCTION wikitree.wt_date_precision(v text) RETURNS wikitree.date_precision
    LANGUAGE sql IMMUTABLE PARALLEL SAFE
    AS $_$
  SELECT CASE
    WHEN v IS NULL OR v !~ '^\d{4}(\d{4})?$' OR substr(v,1,4)::int = 0 THEN NULL
    WHEN length(v) = 4 THEN 'year'
    WHEN substr(v,5,2)::int NOT BETWEEN 1 AND 12 THEN 'year'
    WHEN substr(v,7,2)::int = 0 THEN 'month'
    WHEN substr(v,7,2)::int > extract(day FROM (make_date(substr(v,1,4)::int, substr(v,5,2)::int, 1)
                                                + interval '1 month - 1 day'))::int THEN 'month'
    ELSE 'day'
  END::date_precision
$_$;

-- function: wikitree.wt_date_value(text)
CREATE FUNCTION wikitree.wt_date_value(v text) RETURNS date
    LANGUAGE sql IMMUTABLE PARALLEL SAFE
    AS $$
  SELECT CASE wt_date_precision(v)
    WHEN 'year'  THEN make_date(substr(v,1,4)::int, 1, 1)
    WHEN 'month' THEN make_date(substr(v,1,4)::int, substr(v,5,2)::int, 1)
    WHEN 'day'   THEN make_date(substr(v,1,4)::int, substr(v,5,2)::int, substr(v,7,2)::int)
  END
$$;


SET default_tablespace = '';

SET default_table_access_method = heap;

--changeset baseline:0001-3-tables splitStatements:false stripComments:false
--comment: Tables, sequences, views and column defaults

-- table: dna.ancestor_categories
CREATE TABLE dna.ancestor_categories (
    category_id integer NOT NULL,
    person_id integer,
    private_id integer,
    category text NOT NULL,
    fraction numeric,
    notes text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ancestor_categories_category_check CHECK ((btrim(category) <> ''::text)),
    CONSTRAINT ancestor_categories_check CHECK ((num_nonnulls(person_id, private_id) = 1)),
    CONSTRAINT ancestor_categories_fraction_check CHECK (((fraction > (0)::numeric) AND (fraction <= (1)::numeric)))
);

-- sequence: dna.ancestor_categories_category_id_seq
CREATE SEQUENCE dna.ancestor_categories_category_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- sequence owned by: dna.ancestor_categories_category_id_seq
ALTER SEQUENCE dna.ancestor_categories_category_id_seq OWNED BY dna.ancestor_categories.category_id;

-- table: dna.ethnicity_estimates
CREATE TABLE dna.ethnicity_estimates (
    estimate_id integer NOT NULL,
    person_id integer,
    private_id integer,
    source text NOT NULL,
    as_of date,
    data jsonb NOT NULL,
    notes text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ethnicity_estimates_check CHECK ((num_nonnulls(person_id, private_id) = 1)),
    CONSTRAINT ethnicity_estimates_data_check CHECK ((jsonb_typeof(data) = 'array'::text))
);

-- sequence: dna.ethnicity_estimates_estimate_id_seq
CREATE SEQUENCE dna.ethnicity_estimates_estimate_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- sequence owned by: dna.ethnicity_estimates_estimate_id_seq
ALTER SEQUENCE dna.ethnicity_estimates_estimate_id_seq OWNED BY dna.ethnicity_estimates.estimate_id;

-- table: dna.kits
CREATE TABLE dna.kits (
    notes text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    person_id integer,
    private_id integer,
    kit_id integer NOT NULL,
    site text,
    managed boolean DEFAULT false NOT NULL,
    CONSTRAINT kits_one_person CHECK ((num_nonnulls(person_id, private_id) = 1)),
    CONSTRAINT kits_site_check CHECK ((site = ANY (ARRAY['GEDmatch'::text, 'Ancestry'::text, '23andMe'::text, 'FTDNA'::text, 'MyHeritage'::text])))
);

-- table: dna.kits_23andme
CREATE TABLE dna.kits_23andme (
    kit_id integer NOT NULL,
    site text DEFAULT '23andMe'::text NOT NULL,
    y_haplogroup text,
    mt_haplogroup text,
    CONSTRAINT kits_23andme_site_check CHECK ((site = '23andMe'::text))
);

-- table: dna.kits_ancestry
CREATE TABLE dna.kits_ancestry (
    kit_id integer NOT NULL,
    site text DEFAULT 'Ancestry'::text NOT NULL,
    ancestry_id uuid,
    CONSTRAINT kits_ancestry_site_check CHECK ((site = 'Ancestry'::text))
);

-- table: dna.kits_ftdna
CREATE TABLE dna.kits_ftdna (
    kit_id integer NOT NULL,
    site text DEFAULT 'FTDNA'::text NOT NULL,
    ftdna_kit text,
    y_haplogroup text,
    mt_haplogroup text,
    CONSTRAINT kits_ftdna_site_check CHECK ((site = 'FTDNA'::text))
);

-- table: dna.kits_gedmatch
CREATE TABLE dna.kits_gedmatch (
    kit_id integer NOT NULL,
    site text DEFAULT 'GEDmatch'::text NOT NULL,
    ged_id text NOT NULL,
    exclude_via text[] DEFAULT '{}'::text[] NOT NULL,
    CONSTRAINT kits_gedmatch_ged_id_check CHECK ((ged_id ~ '^[A-Z0-9]+$'::text)),
    CONSTRAINT kits_gedmatch_site_check CHECK ((site = 'GEDmatch'::text))
);

-- table: dna.kits_mh
CREATE TABLE dna.kits_mh (
    kit_id integer NOT NULL,
    y_haplogroup text,
    mt_haplogroup text,
    mh_id character varying(255)
);

-- view: dna.kit_list
CREATE VIEW dna.kit_list AS
 SELECT k.kit_id,
    k.site,
    k.person_id,
    k.private_id,
    g.ged_id,
    g.exclude_via,
    a.ancestry_id,
    f.ftdna_kit,
    COALESCE(t.y_haplogroup, f.y_haplogroup, o.y_haplogroup) AS y_haplogroup,
    COALESCE(t.mt_haplogroup, f.mt_haplogroup, o.mt_haplogroup) AS mt_haplogroup,
    k.notes,
    k.created_at,
    k.updated_at,
    k.managed
   FROM (((((dna.kits k
     LEFT JOIN dna.kits_gedmatch g USING (kit_id))
     LEFT JOIN dna.kits_ancestry a USING (kit_id))
     LEFT JOIN dna.kits_23andme t USING (kit_id))
     LEFT JOIN dna.kits_ftdna f USING (kit_id))
     LEFT JOIN dna.kits_mh o USING (kit_id));

-- sequence: dna.kits_kit_id_seq
CREATE SEQUENCE dna.kits_kit_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- sequence owned by: dna.kits_kit_id_seq
ALTER SEQUENCE dna.kits_kit_id_seq OWNED BY dna.kits.kit_id;

-- table: dna.matches
CREATE TABLE dna.matches (
    match_id integer NOT NULL,
    total_cm numeric DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    kit_id_1 integer NOT NULL,
    kit_id_2 integer NOT NULL,
    CONSTRAINT matches_kit_order CHECK ((kit_id_1 < kit_id_2)),
    CONSTRAINT matches_total_cm_check CHECK ((total_cm >= (0)::numeric))
);

-- view: dna.match_list
CREATE VIEW dna.match_list AS
 SELECT m.match_id,
    m.kit_id_1,
    m.kit_id_2,
    dna.kit_ref(m.kit_id_1) AS ref_1,
    dna.kit_ref(m.kit_id_2) AS ref_2,
    k1.site,
    m.total_cm,
    m.created_at
   FROM (dna.matches m
     JOIN dna.kits k1 ON ((k1.kit_id = m.kit_id_1)));

-- sequence: dna.matches_match_id_seq
CREATE SEQUENCE dna.matches_match_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- sequence owned by: dna.matches_match_id_seq
ALTER SEQUENCE dna.matches_match_id_seq OWNED BY dna.matches.match_id;

-- table: dna.person_tags
CREATE TABLE dna.person_tags (
    tag_id integer NOT NULL,
    person_id integer,
    private_id integer,
    CONSTRAINT person_tags_check CHECK ((num_nonnulls(person_id, private_id) = 1))
);

-- table: dna.segment_admixture
CREATE TABLE dna.segment_admixture (
    run_id integer NOT NULL,
    line text NOT NULL,
    chromosome smallint NOT NULL,
    start_pos integer NOT NULL,
    end_pos integer NOT NULL,
    ged_id_1 text NOT NULL,
    ged_id_2 text NOT NULL,
    calculator text NOT NULL,
    as_of date,
    data jsonb NOT NULL,
    snps_aligned integer,
    snps_with_pop integer,
    alleles_with_pop integer,
    notes text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT segment_admixture_calculator_check CHECK ((btrim(calculator) <> ''::text)),
    CONSTRAINT segment_admixture_check CHECK ((end_pos >= start_pos)),
    CONSTRAINT segment_admixture_check1 CHECK ((ged_id_1 < ged_id_2)),
    CONSTRAINT segment_admixture_chromosome_check CHECK (((chromosome >= 1) AND (chromosome <= 23))),
    CONSTRAINT segment_admixture_data_check CHECK ((jsonb_typeof(data) = 'array'::text)),
    CONSTRAINT segment_admixture_line_check CHECK ((btrim(line) <> ''::text))
);

-- sequence: dna.segment_admixture_run_id_seq
CREATE SEQUENCE dna.segment_admixture_run_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- sequence owned by: dna.segment_admixture_run_id_seq
ALTER SEQUENCE dna.segment_admixture_run_id_seq OWNED BY dna.segment_admixture.run_id;

-- table: dna.segments
CREATE TABLE dna.segments (
    segment_id integer NOT NULL,
    match_id integer NOT NULL,
    chromosome smallint NOT NULL,
    start_pos integer NOT NULL,
    end_pos integer NOT NULL,
    cm numeric NOT NULL,
    snps integer,
    start_rsid text,
    end_rsid text,
    CONSTRAINT segments_check CHECK ((end_pos >= start_pos)),
    CONSTRAINT segments_chromosome_check CHECK (((chromosome >= 1) AND (chromosome <= 23)))
);

-- sequence: dna.segments_segment_id_seq
CREATE SEQUENCE dna.segments_segment_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- sequence owned by: dna.segments_segment_id_seq
ALTER SEQUENCE dna.segments_segment_id_seq OWNED BY dna.segments.segment_id;

-- table: dna.tags
CREATE TABLE dna.tags (
    tag_id integer NOT NULL,
    label text NOT NULL
);

-- sequence: dna.tags_tag_id_seq
CREATE SEQUENCE dna.tags_tag_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- sequence owned by: dna.tags_tag_id_seq
ALTER SEQUENCE dna.tags_tag_id_seq OWNED BY dna.tags.tag_id;

-- table: wikitree.category
CREATE TABLE wikitree.category (
    id integer NOT NULL,
    slug text NOT NULL
);

-- sequence: wikitree.category_id_seq
CREATE SEQUENCE wikitree.category_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- sequence owned by: wikitree.category_id_seq
ALTER SEQUENCE wikitree.category_id_seq OWNED BY wikitree.category.id;

-- table: wikitree.documented_tie
CREATE TABLE wikitree.documented_tie (
    id integer NOT NULL,
    from_wikitree text NOT NULL,
    to_wikitree text NOT NULL,
    category text,
    polarity text,
    confidence text,
    description text,
    source_profile text
);

-- sequence: wikitree.documented_tie_id_seq
CREATE SEQUENCE wikitree.documented_tie_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- sequence owned by: wikitree.documented_tie_id_seq
ALTER SEQUENCE wikitree.documented_tie_id_seq OWNED BY wikitree.documented_tie.id;

-- table: wikitree.import_run
CREATE TABLE wikitree.import_run (
    id integer NOT NULL,
    dump_date text NOT NULL,
    started_at timestamp with time zone DEFAULT now() NOT NULL,
    finished_at timestamp with time zone,
    people integer,
    marriages integer,
    categories integer
);

-- sequence: wikitree.import_run_id_seq
CREATE SEQUENCE wikitree.import_run_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- sequence owned by: wikitree.import_run_id_seq
ALTER SEQUENCE wikitree.import_run_id_seq OWNED BY wikitree.import_run.id;

-- table: wikitree.marriage
CREATE TABLE wikitree.marriage (
    id bigint NOT NULL,
    person_a integer NOT NULL,
    person_b integer NOT NULL,
    marriage_date date,
    date_precision wikitree.date_precision,
    date_qualifier wikitree.date_qualifier,
    place text,
    wt_date_status text,
    wt_place_status text
);

-- sequence: wikitree.marriage_id_seq
CREATE SEQUENCE wikitree.marriage_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- sequence owned by: wikitree.marriage_id_seq
ALTER SEQUENCE wikitree.marriage_id_seq OWNED BY wikitree.marriage.id;

-- table: wikitree.person
CREATE TABLE wikitree.person (
    id integer NOT NULL,
    wikitree_id text NOT NULL,
    prefix text,
    given_names text,
    preferred_name text,
    nicknames text,
    last_name_birth text,
    last_name_current text,
    last_name_other text,
    suffix text,
    gender character(1),
    birth_date date,
    birth_date_precision wikitree.date_precision,
    birth_date_qualifier wikitree.date_qualifier,
    birth_place text,
    death_date date,
    death_date_precision wikitree.date_precision,
    death_date_qualifier wikitree.date_qualifier,
    death_place text,
    father_id integer,
    mother_id integer,
    is_living boolean DEFAULT false NOT NULL,
    privacy smallint,
    no_children boolean DEFAULT false NOT NULL,
    no_siblings boolean DEFAULT false NOT NULL,
    wt_touched timestamp without time zone
);

-- table: wikitree.person_category
CREATE TABLE wikitree.person_category (
    person_id integer NOT NULL,
    category_id integer NOT NULL
);

-- table: wikitree.tree_parent_overrides
CREATE TABLE wikitree.tree_parent_overrides (
    wikitree_id text NOT NULL,
    father text,
    mother text,
    note text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    person_id integer NOT NULL,
    CONSTRAINT tree_parent_overrides_check CHECK ((father <> wikitree_id)),
    CONSTRAINT tree_parent_overrides_check1 CHECK ((mother <> wikitree_id)),
    CONSTRAINT tree_parent_overrides_check2 CHECK (((father IS NOT NULL) OR (mother IS NOT NULL))),
    CONSTRAINT tree_parent_overrides_wikitree_id_check CHECK ((wikitree_id ~ '^.+-[0-9]+$'::text))
);

-- table: wikitree.tree_private
CREATE TABLE wikitree.tree_private (
    id integer NOT NULL,
    wikitree_id text NOT NULL,
    placeholder boolean GENERATED ALWAYS AS ((wikitree_id ~ '-0[0-9]*$'::text)) STORED,
    given_names text,
    last_name_birth text,
    suffix text,
    gender character(1),
    birth_year smallint,
    is_living boolean DEFAULT true NOT NULL,
    father text,
    mother text,
    notes text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT tree_private_check CHECK ((father <> wikitree_id)),
    CONSTRAINT tree_private_check1 CHECK ((mother <> wikitree_id)),
    CONSTRAINT tree_private_gender_check CHECK ((gender = ANY (ARRAY['M'::bpchar, 'F'::bpchar]))),
    CONSTRAINT tree_private_wikitree_id_check CHECK ((wikitree_id ~ '^.+-[0-9]+$'::text))
);

-- sequence: wikitree.tree_private_id_seq
CREATE SEQUENCE wikitree.tree_private_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- sequence owned by: wikitree.tree_private_id_seq
ALTER SEQUENCE wikitree.tree_private_id_seq OWNED BY wikitree.tree_private.id;

-- default: dna.ancestor_categories category_id
ALTER TABLE ONLY dna.ancestor_categories ALTER COLUMN category_id SET DEFAULT nextval('dna.ancestor_categories_category_id_seq'::regclass);

-- default: dna.ethnicity_estimates estimate_id
ALTER TABLE ONLY dna.ethnicity_estimates ALTER COLUMN estimate_id SET DEFAULT nextval('dna.ethnicity_estimates_estimate_id_seq'::regclass);

-- default: dna.kits kit_id
ALTER TABLE ONLY dna.kits ALTER COLUMN kit_id SET DEFAULT nextval('dna.kits_kit_id_seq'::regclass);

-- default: dna.matches match_id
ALTER TABLE ONLY dna.matches ALTER COLUMN match_id SET DEFAULT nextval('dna.matches_match_id_seq'::regclass);

-- default: dna.segment_admixture run_id
ALTER TABLE ONLY dna.segment_admixture ALTER COLUMN run_id SET DEFAULT nextval('dna.segment_admixture_run_id_seq'::regclass);

-- default: dna.segments segment_id
ALTER TABLE ONLY dna.segments ALTER COLUMN segment_id SET DEFAULT nextval('dna.segments_segment_id_seq'::regclass);

-- default: dna.tags tag_id
ALTER TABLE ONLY dna.tags ALTER COLUMN tag_id SET DEFAULT nextval('dna.tags_tag_id_seq'::regclass);

-- default: wikitree.category id
ALTER TABLE ONLY wikitree.category ALTER COLUMN id SET DEFAULT nextval('wikitree.category_id_seq'::regclass);

-- default: wikitree.documented_tie id
ALTER TABLE ONLY wikitree.documented_tie ALTER COLUMN id SET DEFAULT nextval('wikitree.documented_tie_id_seq'::regclass);

-- default: wikitree.import_run id
ALTER TABLE ONLY wikitree.import_run ALTER COLUMN id SET DEFAULT nextval('wikitree.import_run_id_seq'::regclass);

-- default: wikitree.marriage id
ALTER TABLE ONLY wikitree.marriage ALTER COLUMN id SET DEFAULT nextval('wikitree.marriage_id_seq'::regclass);

-- default: wikitree.tree_private id
ALTER TABLE ONLY wikitree.tree_private ALTER COLUMN id SET DEFAULT nextval('wikitree.tree_private_id_seq'::regclass);

--changeset baseline:0001-4-constraints splitStatements:false stripComments:false
--comment: Primary keys, unique and check constraints, indexes

-- constraint: dna.ancestor_categories ancestor_categories_pkey
ALTER TABLE ONLY dna.ancestor_categories
    ADD CONSTRAINT ancestor_categories_pkey PRIMARY KEY (category_id);

-- constraint: dna.ethnicity_estimates ethnicity_estimates_pkey
ALTER TABLE ONLY dna.ethnicity_estimates
    ADD CONSTRAINT ethnicity_estimates_pkey PRIMARY KEY (estimate_id);

-- constraint: dna.kits_23andme kits_23andme_pkey
ALTER TABLE ONLY dna.kits_23andme
    ADD CONSTRAINT kits_23andme_pkey PRIMARY KEY (kit_id);

-- constraint: dna.kits_ancestry kits_ancestry_pkey
ALTER TABLE ONLY dna.kits_ancestry
    ADD CONSTRAINT kits_ancestry_pkey PRIMARY KEY (kit_id);

-- constraint: dna.kits_ftdna kits_ftdna_pkey
ALTER TABLE ONLY dna.kits_ftdna
    ADD CONSTRAINT kits_ftdna_pkey PRIMARY KEY (kit_id);

-- constraint: dna.kits_gedmatch kits_gedmatch_ged_id_key
ALTER TABLE ONLY dna.kits_gedmatch
    ADD CONSTRAINT kits_gedmatch_ged_id_key UNIQUE (ged_id);

-- constraint: dna.kits_gedmatch kits_gedmatch_pkey
ALTER TABLE ONLY dna.kits_gedmatch
    ADD CONSTRAINT kits_gedmatch_pkey PRIMARY KEY (kit_id);

-- constraint: dna.kits kits_kit_id_site_key
ALTER TABLE ONLY dna.kits
    ADD CONSTRAINT kits_kit_id_site_key UNIQUE (kit_id, site);

-- constraint: dna.kits_mh kits_other_pkey
ALTER TABLE ONLY dna.kits_mh
    ADD CONSTRAINT kits_other_pkey PRIMARY KEY (kit_id);

-- constraint: dna.kits kits_pkey
ALTER TABLE ONLY dna.kits
    ADD CONSTRAINT kits_pkey PRIMARY KEY (kit_id);

-- constraint: dna.matches matches_kit_id_1_kit_id_2_key
ALTER TABLE ONLY dna.matches
    ADD CONSTRAINT matches_kit_id_1_kit_id_2_key UNIQUE (kit_id_1, kit_id_2);

-- constraint: dna.matches matches_pkey
ALTER TABLE ONLY dna.matches
    ADD CONSTRAINT matches_pkey PRIMARY KEY (match_id);

-- constraint: dna.segment_admixture segment_admixture_pkey
ALTER TABLE ONLY dna.segment_admixture
    ADD CONSTRAINT segment_admixture_pkey PRIMARY KEY (run_id);

-- constraint: dna.segments segments_pkey
ALTER TABLE ONLY dna.segments
    ADD CONSTRAINT segments_pkey PRIMARY KEY (segment_id);

-- constraint: dna.tags tags_pkey
ALTER TABLE ONLY dna.tags
    ADD CONSTRAINT tags_pkey PRIMARY KEY (tag_id);

-- constraint: wikitree.category category_pkey
ALTER TABLE ONLY wikitree.category
    ADD CONSTRAINT category_pkey PRIMARY KEY (id);

-- constraint: wikitree.category category_slug_key
ALTER TABLE ONLY wikitree.category
    ADD CONSTRAINT category_slug_key UNIQUE (slug);

-- constraint: wikitree.documented_tie documented_tie_pkey
ALTER TABLE ONLY wikitree.documented_tie
    ADD CONSTRAINT documented_tie_pkey PRIMARY KEY (id);

-- constraint: wikitree.import_run import_run_pkey
ALTER TABLE ONLY wikitree.import_run
    ADD CONSTRAINT import_run_pkey PRIMARY KEY (id);

-- constraint: wikitree.marriage marriage_load_pkey
ALTER TABLE ONLY wikitree.marriage
    ADD CONSTRAINT marriage_load_pkey PRIMARY KEY (id);

-- constraint: wikitree.person_category person_category_load_pkey
ALTER TABLE ONLY wikitree.person_category
    ADD CONSTRAINT person_category_load_pkey PRIMARY KEY (person_id, category_id);

-- constraint: wikitree.person person_load_pkey
ALTER TABLE ONLY wikitree.person
    ADD CONSTRAINT person_load_pkey PRIMARY KEY (id);

-- constraint: wikitree.tree_parent_overrides tree_parent_overrides_pkey
ALTER TABLE ONLY wikitree.tree_parent_overrides
    ADD CONSTRAINT tree_parent_overrides_pkey PRIMARY KEY (person_id);

-- constraint: wikitree.tree_private tree_private_id_key
ALTER TABLE ONLY wikitree.tree_private
    ADD CONSTRAINT tree_private_id_key UNIQUE (id);

-- constraint: wikitree.tree_private tree_private_pkey
ALTER TABLE ONLY wikitree.tree_private
    ADD CONSTRAINT tree_private_pkey PRIMARY KEY (wikitree_id);

-- index: dna.ancestor_categories_one_each
CREATE UNIQUE INDEX ancestor_categories_one_each ON dna.ancestor_categories USING btree (COALESCE(person_id, 0), COALESCE(private_id, 0), lower(category));

-- index: dna.ancestor_categories_private_id_idx
CREATE INDEX ancestor_categories_private_id_idx ON dna.ancestor_categories USING btree (private_id);

-- index: dna.ethnicity_estimates_person_id_idx
CREATE INDEX ethnicity_estimates_person_id_idx ON dna.ethnicity_estimates USING btree (person_id);

-- index: dna.ethnicity_estimates_private_id_idx
CREATE INDEX ethnicity_estimates_private_id_idx ON dna.ethnicity_estimates USING btree (private_id);

-- index: dna.kits_person_id_idx
CREATE INDEX kits_person_id_idx ON dna.kits USING btree (person_id);

-- index: dna.kits_private_id_idx
CREATE INDEX kits_private_id_idx ON dna.kits USING btree (private_id);

-- index: dna.matches_kit_id_2_idx
CREATE INDEX matches_kit_id_2_idx ON dna.matches USING btree (kit_id_2);

-- index: dna.person_tags_one_each
CREATE UNIQUE INDEX person_tags_one_each ON dna.person_tags USING btree (tag_id, COALESCE(person_id, 0), COALESCE(private_id, 0));

-- index: dna.person_tags_person_id_idx
CREATE INDEX person_tags_person_id_idx ON dna.person_tags USING btree (person_id);

-- index: dna.person_tags_private_id_idx
CREATE INDEX person_tags_private_id_idx ON dna.person_tags USING btree (private_id);

-- index: dna.segment_admixture_kit_1_idx
CREATE INDEX segment_admixture_kit_1_idx ON dna.segment_admixture USING btree (ged_id_1);

-- index: dna.segment_admixture_kit_2_idx
CREATE INDEX segment_admixture_kit_2_idx ON dna.segment_admixture USING btree (ged_id_2);

-- index: dna.segment_admixture_line_idx
CREATE INDEX segment_admixture_line_idx ON dna.segment_admixture USING btree (lower(line));

-- index: dna.segments_match_id_idx
CREATE INDEX segments_match_id_idx ON dna.segments USING btree (match_id);

-- index: dna.tags_label_idx
CREATE UNIQUE INDEX tags_label_idx ON dna.tags USING btree (lower(label));

-- index: wikitree.marriage_load_person_a_idx
CREATE INDEX marriage_load_person_a_idx ON wikitree.marriage USING btree (person_a);

-- index: wikitree.marriage_load_person_b_idx
CREATE INDEX marriage_load_person_b_idx ON wikitree.marriage USING btree (person_b);

-- index: wikitree.person_category_load_category_id_idx
CREATE INDEX person_category_load_category_id_idx ON wikitree.person_category USING btree (category_id);

-- index: wikitree.person_load_expr_idx
CREATE INDEX person_load_expr_idx ON wikitree.person USING gin ((((COALESCE(birth_place, ''::text) || ' | '::text) || COALESCE(death_place, ''::text))) wikitree.gin_trgm_ops);

-- index: wikitree.person_load_father_id_idx
CREATE INDEX person_load_father_id_idx ON wikitree.person USING btree (father_id) WHERE (father_id IS NOT NULL);

-- index: wikitree.person_load_lower_birth_date_idx
CREATE INDEX person_load_lower_birth_date_idx ON wikitree.person USING btree (lower(last_name_birth) text_pattern_ops, birth_date);

-- index: wikitree.person_load_lower_birth_date_idx1
CREATE INDEX person_load_lower_birth_date_idx1 ON wikitree.person USING btree (lower(last_name_current) text_pattern_ops, birth_date);

-- index: wikitree.person_load_mother_id_idx
CREATE INDEX person_load_mother_id_idx ON wikitree.person USING btree (mother_id) WHERE (mother_id IS NOT NULL);

-- index: wikitree.person_load_wikitree_id_idx
CREATE INDEX person_load_wikitree_id_idx ON wikitree.person USING btree (wikitree_id);

-- index: wikitree.tree_parent_overrides_father_idx
CREATE INDEX tree_parent_overrides_father_idx ON wikitree.tree_parent_overrides USING btree (father);

-- index: wikitree.tree_parent_overrides_mother_idx
CREATE INDEX tree_parent_overrides_mother_idx ON wikitree.tree_parent_overrides USING btree (mother);

-- index: wikitree.tree_parent_overrides_wikitree_id_idx
CREATE INDEX tree_parent_overrides_wikitree_id_idx ON wikitree.tree_parent_overrides USING btree (wikitree_id);

-- index: wikitree.tree_private_father_idx
CREATE INDEX tree_private_father_idx ON wikitree.tree_private USING btree (father);

-- index: wikitree.tree_private_lower_idx
CREATE INDEX tree_private_lower_idx ON wikitree.tree_private USING btree (lower(wikitree_id));

-- index: wikitree.tree_private_mother_idx
CREATE INDEX tree_private_mother_idx ON wikitree.tree_private USING btree (mother);

--changeset baseline:0001-5-triggers splitStatements:false stripComments:false
--comment: Triggers and foreign keys

-- trigger: dna.ancestor_categories ancestor_categories_check_person
CREATE TRIGGER ancestor_categories_check_person BEFORE INSERT OR UPDATE OF person_id ON dna.ancestor_categories FOR EACH ROW EXECUTE FUNCTION dna.ancestor_categories_check_person();

-- trigger: dna.ancestor_categories ancestor_categories_touch
CREATE TRIGGER ancestor_categories_touch BEFORE UPDATE ON dna.ancestor_categories FOR EACH ROW EXECUTE FUNCTION dna.touch_updated_at();

-- trigger: dna.ethnicity_estimates ethnicity_estimates_touch
CREATE TRIGGER ethnicity_estimates_touch BEFORE UPDATE ON dna.ethnicity_estimates FOR EACH ROW EXECUTE FUNCTION dna.touch_updated_at();

-- trigger: dna.kits kits_check_person
CREATE TRIGGER kits_check_person BEFORE INSERT OR UPDATE OF person_id ON dna.kits FOR EACH ROW EXECUTE FUNCTION dna.kits_check_person();

-- trigger: dna.kits_mh kits_other_check
CREATE TRIGGER kits_other_check BEFORE INSERT OR UPDATE ON dna.kits_mh FOR EACH ROW EXECUTE FUNCTION dna.kits_other_check();

-- trigger: dna.kits kits_touch
CREATE TRIGGER kits_touch BEFORE UPDATE ON dna.kits FOR EACH ROW EXECUTE FUNCTION dna.touch_updated_at();

-- trigger: dna.matches matches_one_site
CREATE TRIGGER matches_one_site BEFORE INSERT OR UPDATE ON dna.matches FOR EACH ROW EXECUTE FUNCTION dna.matches_one_site();

-- trigger: dna.matches matches_total
CREATE TRIGGER matches_total BEFORE INSERT OR UPDATE ON dna.matches FOR EACH ROW EXECUTE FUNCTION dna.matches_total();

-- trigger: dna.person_tags person_tags_check_person
CREATE TRIGGER person_tags_check_person BEFORE INSERT OR UPDATE OF person_id ON dna.person_tags FOR EACH ROW EXECUTE FUNCTION dna.person_tags_check_person();

-- trigger: dna.segment_admixture segment_admixture_touch
CREATE TRIGGER segment_admixture_touch BEFORE UPDATE ON dna.segment_admixture FOR EACH ROW EXECUTE FUNCTION dna.touch_updated_at();

-- trigger: dna.segments segments_touch_match
CREATE TRIGGER segments_touch_match AFTER INSERT OR DELETE OR UPDATE ON dna.segments FOR EACH ROW EXECUTE FUNCTION dna.segments_touch_match();

-- trigger: wikitree.tree_parent_overrides tree_parent_overrides_check
CREATE TRIGGER tree_parent_overrides_check BEFORE INSERT OR UPDATE OF person_id ON wikitree.tree_parent_overrides FOR EACH ROW EXECUTE FUNCTION wikitree.tree_parent_overrides_check();

-- trigger: wikitree.tree_parent_overrides tree_parent_overrides_touch
CREATE TRIGGER tree_parent_overrides_touch BEFORE UPDATE ON wikitree.tree_parent_overrides FOR EACH ROW EXECUTE FUNCTION wikitree.tree_private_touch();

-- trigger: wikitree.tree_private tree_private_touch
CREATE TRIGGER tree_private_touch BEFORE UPDATE ON wikitree.tree_private FOR EACH ROW EXECUTE FUNCTION wikitree.tree_private_touch();

-- fk constraint: dna.ancestor_categories ancestor_categories_private_id_fkey
ALTER TABLE ONLY dna.ancestor_categories
    ADD CONSTRAINT ancestor_categories_private_id_fkey FOREIGN KEY (private_id) REFERENCES wikitree.tree_private(id) ON DELETE RESTRICT;

-- fk constraint: dna.ethnicity_estimates ethnicity_estimates_private_id_fkey
ALTER TABLE ONLY dna.ethnicity_estimates
    ADD CONSTRAINT ethnicity_estimates_private_id_fkey FOREIGN KEY (private_id) REFERENCES wikitree.tree_private(id) ON DELETE RESTRICT;

-- fk constraint: dna.kits_23andme kits_23andme_kit_id_site_fkey
ALTER TABLE ONLY dna.kits_23andme
    ADD CONSTRAINT kits_23andme_kit_id_site_fkey FOREIGN KEY (kit_id, site) REFERENCES dna.kits(kit_id, site) ON DELETE CASCADE;

-- fk constraint: dna.kits_ancestry kits_ancestry_kit_id_site_fkey
ALTER TABLE ONLY dna.kits_ancestry
    ADD CONSTRAINT kits_ancestry_kit_id_site_fkey FOREIGN KEY (kit_id, site) REFERENCES dna.kits(kit_id, site) ON DELETE CASCADE;

-- fk constraint: dna.kits_ftdna kits_ftdna_kit_id_site_fkey
ALTER TABLE ONLY dna.kits_ftdna
    ADD CONSTRAINT kits_ftdna_kit_id_site_fkey FOREIGN KEY (kit_id, site) REFERENCES dna.kits(kit_id, site) ON DELETE CASCADE;

-- fk constraint: dna.kits_gedmatch kits_gedmatch_kit_id_site_fkey
ALTER TABLE ONLY dna.kits_gedmatch
    ADD CONSTRAINT kits_gedmatch_kit_id_site_fkey FOREIGN KEY (kit_id, site) REFERENCES dna.kits(kit_id, site) ON DELETE CASCADE;

-- fk constraint: dna.kits_mh kits_other_kit_id_fkey
ALTER TABLE ONLY dna.kits_mh
    ADD CONSTRAINT kits_other_kit_id_fkey FOREIGN KEY (kit_id) REFERENCES dna.kits(kit_id) ON DELETE CASCADE;

-- fk constraint: dna.kits kits_private_id_fkey
ALTER TABLE ONLY dna.kits
    ADD CONSTRAINT kits_private_id_fkey FOREIGN KEY (private_id) REFERENCES wikitree.tree_private(id) ON DELETE RESTRICT;

-- fk constraint: dna.matches matches_kit_id_1_fkey
ALTER TABLE ONLY dna.matches
    ADD CONSTRAINT matches_kit_id_1_fkey FOREIGN KEY (kit_id_1) REFERENCES dna.kits(kit_id) ON DELETE CASCADE;

-- fk constraint: dna.matches matches_kit_id_2_fkey
ALTER TABLE ONLY dna.matches
    ADD CONSTRAINT matches_kit_id_2_fkey FOREIGN KEY (kit_id_2) REFERENCES dna.kits(kit_id) ON DELETE CASCADE;

-- fk constraint: dna.person_tags person_tags_private_id_fkey
ALTER TABLE ONLY dna.person_tags
    ADD CONSTRAINT person_tags_private_id_fkey FOREIGN KEY (private_id) REFERENCES wikitree.tree_private(id) ON DELETE CASCADE;

-- fk constraint: dna.person_tags person_tags_tag_id_fkey
ALTER TABLE ONLY dna.person_tags
    ADD CONSTRAINT person_tags_tag_id_fkey FOREIGN KEY (tag_id) REFERENCES dna.tags(tag_id) ON DELETE CASCADE;

-- fk constraint: dna.segment_admixture segment_admixture_ged_id_1_fkey
ALTER TABLE ONLY dna.segment_admixture
    ADD CONSTRAINT segment_admixture_ged_id_1_fkey FOREIGN KEY (ged_id_1) REFERENCES dna.kits_gedmatch(ged_id) ON UPDATE CASCADE ON DELETE CASCADE;

-- fk constraint: dna.segment_admixture segment_admixture_ged_id_2_fkey
ALTER TABLE ONLY dna.segment_admixture
    ADD CONSTRAINT segment_admixture_ged_id_2_fkey FOREIGN KEY (ged_id_2) REFERENCES dna.kits_gedmatch(ged_id) ON UPDATE CASCADE ON DELETE CASCADE;

-- fk constraint: dna.segments segments_match_id_fkey
ALTER TABLE ONLY dna.segments
    ADD CONSTRAINT segments_match_id_fkey FOREIGN KEY (match_id) REFERENCES dna.matches(match_id) ON DELETE CASCADE;


--
-- PostgreSQL database dump complete
--
