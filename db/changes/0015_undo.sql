--liquibase formatted sql

--changeset cognate:0015-1-change-log splitStatements:false stripComments:false
--comment: What each change made in the app did to every row, so that it can be undone

-- One change is one thing somebody did in the app ("Deleted Zoë Tester"), however many rows and
-- requests it took. dna-api names it by setting cognate.change (its id) and cognate.change_label
-- on the connection. Without them nothing is recorded: what WikiTree fetches save, and segment
-- imports, are not changes to undo.
CREATE TABLE dna.changes (
    change_id uuid PRIMARY KEY,
    seq       bigint GENERATED ALWAYS AS IDENTITY,
    label     text NOT NULL,
    made_at   timestamp with time zone NOT NULL DEFAULT clock_timestamp(),
    undoes    uuid UNIQUE REFERENCES dna.changes ON DELETE CASCADE  -- this one took that one back
);
CREATE INDEX changes_newest ON dna.changes (seq DESC) WHERE undoes IS NULL;

-- Each row the change touched, before its first touch and after its last. No `before`: the change
-- made the row; no `after`: it deleted it. Columns the database works out itself are left out.
CREATE TABLE dna.change_rows (
    change_id uuid NOT NULL REFERENCES dna.changes ON DELETE CASCADE,
    tbl       text NOT NULL,
    key       jsonb NOT NULL,
    before    jsonb,
    after     jsonb,
    PRIMARY KEY (change_id, tbl, key)
);
CREATE INDEX change_rows_row ON dna.change_rows (tbl, key);

-- The tables that are recorded. `rank`: a row refers only to rows of a lower rank. `derived`:
-- worked out from the rest and replaced whenever that is done again, so an undo puts back what
-- still fits and leaves the rest.
CREATE FUNCTION dna.change_tables() RETURNS TABLE(tbl text, rank integer, keys text[], derived boolean)
    LANGUAGE sql IMMUTABLE
    AS $$
    VALUES ('wikitree.tree_private',          1, ARRAY['id'], false),
           ('dna.kits',                       2, ARRAY['kit_id'], false),
           ('wikitree.tree_parent_overrides', 3, ARRAY['person_id'], false),
           ('dna.kits_gedmatch',              3, ARRAY['kit_id'], false),
           ('dna.kits_ancestry',              3, ARRAY['kit_id'], false),
           ('dna.kits_ftdna',                 3, ARRAY['kit_id'], false),
           ('dna.kits_23andme',               3, ARRAY['kit_id'], false),
           ('dna.kits_mh',                    3, ARRAY['kit_id'], false),
           ('dna.person_tags',                3, ARRAY['tag_id', 'person_id', 'private_id'], false),
           ('dna.ancestor_categories',        3, ARRAY['category_id'], false),
           ('wikitree.documented_tie',        3, ARRAY['id'], false),
           ('dna.person_merges',              3, ARRAY['merge_id'], false),
           ('dna.matches',                    3, ARRAY['match_id'], false),
           ('dna.segments',                   4, ARRAY['segment_id'], false),
           ('dna.reconstructions',            4, ARRAY['reconstruction_id'], true),
           ('dna.tree_checks',                4, ARRAY['tree_check_id'], true),
           ('dna.reconstruction_segments',    5, ARRAY['reconstruction_id', 'segment_id', 'base_kit_id'], true),
           ('dna.tree_check_pairs',           5, ARRAY['tree_check_id', 'other'], true),
           ('dna.segment_sides',              5, ARRAY['base_kit_id', 'segment_id'], true),
           ('dna.side_conflicts',             5, ARRAY['conflict_id'], true)
$$;

CREATE FUNCTION dna.change_key(t text, img jsonb) RETURNS jsonb
    LANGUAGE sql IMMUTABLE
    AS $$
    SELECT jsonb_object_agg(k, img->k) FROM dna.change_tables() c, unnest(c.keys) k WHERE c.tbl = t
$$;

CREATE FUNCTION dna.note_change(c uuid, t text, was jsonb, now_is jsonb) RETURNS void
    LANGUAGE plpgsql
    AS $$
DECLARE
    k jsonb := dna.change_key(t, coalesce(now_is, was));
BEGIN
    IF NOT EXISTS (SELECT 1 FROM dna.changes WHERE change_id = c) THEN
        INSERT INTO dna.changes (change_id, label)
        VALUES (c, coalesce(nullif(current_setting('cognate.change_label', true), ''), 'A change'));
        DELETE FROM dna.changes WHERE made_at < now() - interval '90 days';
    END IF;
    INSERT INTO dna.change_rows (change_id, tbl, key, before, after) VALUES (c, t, k, was, now_is)
    ON CONFLICT (change_id, tbl, key) DO UPDATE SET after = EXCLUDED.after;
    -- made and deleted again, or changed back: nothing happened to it
    DELETE FROM dna.change_rows r
     WHERE r.change_id = c AND r.tbl = t AND r.key = k AND r.before IS NOT DISTINCT FROM r.after;
END $$;

CREATE FUNCTION dna.record_change() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    c uuid := current_setting('cognate.change')::uuid;
    t text := TG_TABLE_SCHEMA || '.' || TG_TABLE_NAME;
    made_up text[] := ARRAY['updated_at'] || CASE WHEN t = 'wikitree.tree_private' THEN ARRAY['placeholder'] END;
    was jsonb := CASE WHEN TG_OP <> 'INSERT' THEN to_jsonb(OLD) - made_up END;
    now_is jsonb := CASE WHEN TG_OP <> 'DELETE' THEN to_jsonb(NEW) - made_up END;
BEGIN
    IF was IS NOT DISTINCT FROM now_is THEN
        RETURN NULL;
    END IF;
    IF TG_OP = 'UPDATE' AND dna.change_key(t, was) <> dna.change_key(t, now_is) THEN
        PERFORM dna.note_change(c, t, was, NULL);
        PERFORM dna.note_change(c, t, NULL, now_is);
    ELSE
        PERFORM dna.note_change(c, t, was, now_is);
    END IF;
    RETURN NULL;
END $$;

DO $$
DECLARE
    t text;
BEGIN
    FOR t IN SELECT tbl FROM dna.change_tables() LOOP
        EXECUTE format('CREATE TRIGGER record_change AFTER INSERT OR UPDATE OR DELETE ON %s FOR EACH ROW '
                       'WHEN (current_setting(''cognate.change'', true) <> '''') '
                       'EXECUTE FUNCTION dna.record_change()', t);
    END LOOP;
END $$;

--changeset cognate:0015-2-undo splitStatements:false stripComments:false
--comment: Undoing a recorded change, and doing it again

-- A WHERE condition for one row, written out so that its index is used.
CREATE FUNCTION dna.change_where(key jsonb) RETURNS text
    LANGUAGE sql IMMUTABLE
    AS $$
    SELECT string_agg(CASE WHEN value IS NULL THEN format('%I IS NULL', k) ELSE format('%I = %L', k, value) END, ' AND ')
    FROM jsonb_each_text(key) e(k, value)
$$;

-- An image as it would be now: where the real WikiTree profile has since taken a stand-in's
-- place (wikitree.save_profiles), what was on the stand-in is on the profile.
CREATE FUNCTION dna.change_image(img jsonb) RETURNS jsonb
    LANGUAGE plpgsql STABLE
    AS $$
DECLARE
    pre text;
    p integer;
BEGIN
    FOREACH pre IN ARRAY ARRAY['', 'other_'] LOOP
        IF img->>(pre || 'private_id') IS NOT NULL THEN
            SELECT r.person_id INTO p FROM wikitree.replaced_standins r
             WHERE r.before->>'id' = img->>(pre || 'private_id')
               AND NOT EXISTS (SELECT 1 FROM wikitree.tree_private t WHERE t.id = (r.before->>'id')::integer)
             ORDER BY r.replaced_at DESC LIMIT 1;
            IF FOUND THEN
                img := img || jsonb_build_object(pre || 'private_id', NULL, pre || 'person_id', p);
            END IF;
        END IF;
    END LOOP;
    RETURN img;
END $$;

-- What to call a row, for a person to read.
CREATE FUNCTION dna.change_subject(t text, img jsonb) RETURNS text
    LANGUAGE sql STABLE
    AS $$
    SELECT CASE
        WHEN t = 'wikitree.tree_private' THEN
            coalesce(nullif(concat_ws(' ', img->>'given_names', img->>'last_name_birth'), ''), img->>'wikitree_id')
        WHEN t = 'wikitree.tree_parent_overrides' THEN 'The parents of ' || (img->>'wikitree_id')
        WHEN t = 'dna.person_tags' THEN 'A tag'
        WHEN t LIKE 'dna.kits%' OR t IN ('dna.matches', 'dna.segments') THEN 'A DNA test'
        ELSE 'Something in it' END
$$;

-- Put every row of change `c` back as it was before it, recording that as change `as_change`.
-- A row is only put back if what the change did to it still stands; anything else is refused
-- (SQLSTATE CG001, with a message for a person to read), and then nothing is changed. What else
-- has happened to the row since is kept.
CREATE FUNCTION dna.take_back(c uuid, as_change uuid) RETURNS void
    LANGUAGE plpgsql
    AS $$
DECLARE
    r record;
    was jsonb;          -- the row before the change: what it goes back to
    did jsonb;          -- after it
    cur jsonb;          -- now
    k jsonb;
    todo jsonb;
    clash text;
    later text;
    n integer := 0;
    step integer;
BEGIN
    PERFORM set_config('cognate.change', as_change::text, true);
    CREATE TEMP TABLE IF NOT EXISTS take_back_todo (
        tbl text, rank integer, derived boolean, key jsonb, was jsonb, did jsonb, act text) ON COMMIT DROP;
    TRUNCATE take_back_todo;

    FOR r IN SELECT x.*, t.rank, t.derived FROM dna.change_rows x JOIN dna.change_tables() t USING (tbl)
              WHERE x.change_id = c LOOP
        was := dna.change_image(r.before);
        did := dna.change_image(r.after);
        k := dna.change_key(r.tbl, coalesce(did, was));
        cur := NULL;
        EXECUTE format('SELECT to_jsonb(t) FROM %s t WHERE %s', r.tbl, dna.change_where(k)) INTO cur;
        clash := NULL;
        IF did IS NULL THEN
            IF cur IS NOT NULL THEN
                clash := 'is here again already';
            ELSIF r.tbl = 'wikitree.tree_private' AND EXISTS (
                    SELECT 1 FROM wikitree.tree_private t
                     WHERE lower(t.wikitree_id) = lower(was->>'wikitree_id') OR t.wt_id = (was->>'wt_id')::integer
                    UNION ALL
                    SELECT 1 FROM wikitree.person p WHERE p.wikitree_id = was->>'wikitree_id') THEN
                clash := 'is here again already';
            END IF;
        ELSIF cur IS NULL THEN
            -- WikiTree's own profile took its place, or WikiTree now says the same
            CONTINUE WHEN r.tbl = 'wikitree.tree_private' AND EXISTS (
                SELECT 1 FROM wikitree.replaced_standins s WHERE s.before->>'id' = did->>'id');
            CONTINUE WHEN was IS NULL AND r.tbl = 'wikitree.tree_parent_overrides';
            clash := 'has been removed since';
        ELSIF EXISTS (SELECT 1 FROM jsonb_each(did) d
                       WHERE (was IS NULL OR was->d.key IS DISTINCT FROM d.value)
                         AND (was IS NOT NULL OR d.key NOT LIKE 'wt\_%')
                         AND cur->d.key IS DISTINCT FROM d.value) THEN
            clash := 'has been changed since';
        END IF;
        IF clash IS NOT NULL THEN
            CONTINUE WHEN r.derived;
            SELECT o.label INTO later FROM dna.change_rows x JOIN dna.changes o USING (change_id)
             WHERE x.tbl = r.tbl AND x.key = r.key AND o.undoes IS NULL
               AND o.seq > (SELECT b.seq FROM dna.changes b WHERE b.change_id = c)
               AND NOT EXISTS (SELECT 1 FROM dna.changes u WHERE u.undoes = o.change_id)
             ORDER BY o.seq DESC LIMIT 1;
            RAISE EXCEPTION '% %.%', dna.change_subject(r.tbl, coalesce(cur, was, did)), clash,
                CASE WHEN later IS NOT NULL THEN format(' Undo "%s" first.', later) ELSE '' END
                USING ERRCODE = 'CG001';
        END IF;
        INSERT INTO take_back_todo VALUES (r.tbl, r.rank, r.derived, k, was, did,
            CASE WHEN did IS NULL THEN 'insert' WHEN was IS NULL THEN 'delete' ELSE 'update' END);
        n := n + 1;
    END LOOP;
    IF n = 0 THEN
        RAISE EXCEPTION 'What this did has been replaced by what WikiTree has.' USING ERRCODE = 'CG001';
    END IF;

    -- People and kits come first and go last, since everything else hangs on them. In between, rows
    -- go before others can take their place.
    FOR step IN 1..5 LOOP
        FOR r IN SELECT * FROM take_back_todo t
                  WHERE CASE step WHEN 1 THEN act = 'insert' AND rank <= 2
                                  WHEN 2 THEN act = 'delete' AND rank > 2
                                  WHEN 3 THEN act = 'update'
                                  WHEN 4 THEN act = 'insert' AND rank > 2
                                  ELSE act = 'delete' AND rank <= 2 END
                  ORDER BY CASE WHEN act = 'delete' THEN -rank ELSE rank END, key LOOP
            IF r.act = 'delete' THEN
                EXECUTE format('DELETE FROM %s WHERE %s', r.tbl, dna.change_where(r.key));
            ELSIF r.act = 'update' THEN
                SELECT jsonb_object_agg(e.key, e.value) INTO todo FROM jsonb_each(r.was) e
                 WHERE r.did->e.key IS DISTINCT FROM e.value;
                EXECUTE (SELECT format('UPDATE %s t SET (%s) = ROW(%s) FROM jsonb_populate_record(NULL::%s, $1) v WHERE %s',
                                       r.tbl, string_agg(quote_ident(f), ', '), string_agg('v.' || quote_ident(f), ', '), r.tbl,
                                       (SELECT string_agg(format('t.%I = %L', kk, kv), ' AND ') FROM jsonb_each_text(r.key) q(kk, kv)))
                           FROM jsonb_object_keys(todo) f) USING todo;
            ELSE
                BEGIN
                    EXECUTE (SELECT format('INSERT INTO %s (%s) OVERRIDING SYSTEM VALUE '
                                           'SELECT %2$s FROM jsonb_populate_record(NULL::%1$s, $1)',
                                           r.tbl, string_agg(quote_ident(f), ', '))
                               FROM jsonb_object_keys(r.was) f) USING r.was;
                EXCEPTION WHEN foreign_key_violation OR unique_violation THEN
                    IF NOT r.derived THEN RAISE; END IF;
                END;
            END IF;
        END LOOP;
    END LOOP;

    -- Something added since went with what was taken away: that would be a surprise.
    SELECT dna.change_subject(x.tbl, x.before) INTO clash
      FROM dna.change_rows x JOIN dna.change_tables() t USING (tbl)
     WHERE x.change_id = as_change AND x.after IS NULL AND NOT t.derived
       AND NOT EXISTS (SELECT 1 FROM take_back_todo d WHERE d.act = 'delete' AND d.tbl = x.tbl AND d.key = x.key)
     LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION '% has been added to it since. Remove that first.', clash USING ERRCODE = 'CG001';
    END IF;

    -- Parents are named by ID, so nothing but this keeps them in step.
    SELECT x.wikitree_id INTO clash
      FROM (SELECT wikitree_id, father, mother FROM wikitree.tree_private
            UNION ALL SELECT wikitree_id, father, mother FROM wikitree.tree_parent_overrides) x
      JOIN take_back_todo d ON d.tbl = 'wikitree.tree_private' AND d.did->>'wikitree_id' IN (x.father, x.mother)
     WHERE wikitree.tree_id(d.did->>'wikitree_id') IS NULL LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION '% has been given them as a parent since. Change that first.', clash USING ERRCODE = 'CG001';
    END IF;
    FOR r IN SELECT d.tbl, coalesce(t.wikitree_id, o.wikitree_id) AS wikitree_id, p.parent
               FROM take_back_todo d
               LEFT JOIN wikitree.tree_private t ON d.tbl = 'wikitree.tree_private' AND t.id = (d.key->>'id')::integer
               LEFT JOIN wikitree.tree_parent_overrides o
                      ON d.tbl = 'wikitree.tree_parent_overrides' AND o.person_id = (d.key->>'person_id')::integer
               CROSS JOIN LATERAL (VALUES (coalesce(t.father, o.father), 'father'),
                                          (coalesce(t.mother, o.mother), 'mother')) p(parent, role)
              WHERE d.tbl IN ('wikitree.tree_private', 'wikitree.tree_parent_overrides')
                AND p.parent IS NOT NULL AND d.did->>p.role IS DISTINCT FROM p.parent LOOP
        IF wikitree.tree_id(r.parent) IS NULL THEN
            RAISE EXCEPTION '%''s parent % isn''t here any more. Put them back first.', r.wikitree_id, r.parent
                USING ERRCODE = 'CG001';
        ELSIF EXISTS (SELECT 1 FROM wikitree.tree_ancestry(ARRAY[r.parent]) a WHERE a.wikitree_id = r.wikitree_id) THEN
            RAISE EXCEPTION '% has become an ancestor of % since.', r.wikitree_id, r.parent USING ERRCODE = 'CG001';
        END IF;
    END LOOP;

    -- a fetch still waiting for someone who is gone again
    DELETE FROM wikitree.fetch_jobs j USING take_back_todo d
     WHERE d.act = 'delete' AND d.tbl = 'wikitree.tree_private' AND j.state = 'queued'
       AND lower(j.wikitree_id) = lower(d.did->>'wikitree_id');
    PERFORM set_config('cognate.change', '', true);
END $$;

-- Undo a change, or (again) do an undone one once more. Returns
--   {label, undone, people: IDs of those concerned who are in the tree now, the ones put back
--    first, restored: [{wikitree_id, is_living}] private people put back}
-- or {refused: why, for a person to read}, or {unknown: true}.
CREATE FUNCTION dna.undo_change(c uuid, again boolean DEFAULT false) RETURNS jsonb
    LANGUAGE plpgsql
    AS $$
DECLARE
    ch dna.changes;
    u uuid;
    as_change uuid := gen_random_uuid();
    result jsonb;
BEGIN
    SELECT * INTO ch FROM dna.changes WHERE change_id = c AND undoes IS NULL FOR UPDATE;
    IF NOT FOUND THEN
        RETURN '{"unknown": true}';
    END IF;
    SELECT change_id INTO u FROM dna.changes WHERE undoes = c;
    IF again <> (u IS NOT NULL) THEN
        RETURN jsonb_build_object('refused', CASE WHEN again THEN 'It has not been undone.' ELSE 'It is undone already.' END);
    END IF;
    BEGIN
        INSERT INTO dna.changes (change_id, label) VALUES (as_change, ch.label);
        PERFORM dna.take_back(coalesce(u, c), as_change);
    EXCEPTION
        WHEN SQLSTATE 'CG001' THEN
            RETURN jsonb_build_object('refused', SQLERRM);
        WHEN integrity_constraint_violation OR raise_exception THEN
            RETURN jsonb_build_object('refused', 'Something entered since depends on it, or has taken its place.');
    END;

    WITH x AS (SELECT r.tbl, r.before, dna.change_image(coalesce(r.after, r.before)) AS img
               FROM dna.change_rows r WHERE r.change_id = as_change),
    who AS (
        SELECT DISTINCT ON (w) w, ord FROM (
            SELECT CASE WHEN x.tbl = 'wikitree.tree_private' THEN x.img->>'wikitree_id'
                        ELSE wikitree.tree_wikitree_id((x.img->>'person_id')::integer, (x.img->>'private_id')::integer) END AS w,
                   CASE WHEN x.tbl <> 'wikitree.tree_private' THEN 3 WHEN x.before IS NULL THEN 1 ELSE 2 END AS ord
            FROM x) y
        WHERE w IS NOT NULL AND wikitree.tree_id(w) IS NOT NULL ORDER BY w, ord)
    SELECT jsonb_build_object('label', ch.label, 'undone', NOT again,
        'people', (SELECT coalesce(jsonb_agg(w ORDER BY ord, w), '[]') FROM who),
        'restored', (SELECT coalesce(jsonb_agg(jsonb_build_object('wikitree_id', img->'wikitree_id', 'is_living', img->'is_living')), '[]')
                     FROM x WHERE tbl = 'wikitree.tree_private' AND before IS NULL)) INTO result;

    IF again THEN      -- it stands as it did at first, and can be undone as it could then
        DELETE FROM dna.changes WHERE change_id IN (u, as_change);
    ELSE
        UPDATE dna.changes SET undoes = c WHERE change_id = as_change;
    END IF;
    RETURN result;
END $$;

COMMENT ON TABLE dna.changes IS
    'What was done in the app, kept 90 days so that it can be undone (dna.undo_change). The rows are in dna.change_rows.';
