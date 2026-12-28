--liquibase formatted sql

--changeset cognate:0003-1-person-notes splitStatements:false stripComments:false
--comment: Private notes on people from WikiTree

-- What somebody wants to remember about a person on WikiTree without saying it there. Fetching
-- from WikiTree never touches it. A private person's notes are on their own row.
CREATE TABLE wikitree.person_notes (
    person_id  integer PRIMARY KEY,
    notes      text NOT NULL CHECK (notes <> ''),
    created_at timestamp with time zone NOT NULL DEFAULT now(),
    updated_at timestamp with time zone NOT NULL DEFAULT now()
);

CREATE TRIGGER person_notes_touch BEFORE UPDATE ON wikitree.person_notes
    FOR EACH ROW EXECUTE FUNCTION wikitree.tree_private_touch();
CREATE TRIGGER record_change AFTER INSERT OR UPDATE OR DELETE ON wikitree.person_notes FOR EACH ROW
    WHEN (current_setting('cognate.change', true) <> '') EXECUTE FUNCTION dna.record_change();

-- The notes of stand-ins that their WikiTree profile has replaced had nowhere to go until now.
INSERT INTO wikitree.person_notes (person_id, notes)
SELECT r.person_id, string_agg(r.before->>'notes', E'\n\n' ORDER BY r.replaced_at)
  FROM wikitree.replaced_standins r JOIN wikitree.person p ON p.id = r.person_id
 WHERE btrim(r.before->>'notes', E' \t\r\n') <> ''
 GROUP BY r.person_id;

COMMENT ON TABLE wikitree.replaced_standins IS
    'Private rows that a WikiTree profile took the place of, as they were. Their notes are in wikitree.person_notes too.';

-- The functions below are as in 0001, with wikitree.person_notes added.

CREATE OR REPLACE FUNCTION dna.change_tables() RETURNS TABLE(tbl text, rank integer, keys text[], derived boolean)
    LANGUAGE sql IMMUTABLE
    AS $$
    VALUES ('wikitree.tree_private',          1, ARRAY['id'], false),
           ('dna.kits',                       2, ARRAY['kit_id'], false),
           ('wikitree.tree_parent_overrides', 3, ARRAY['person_id'], false),
           ('wikitree.person_notes',          3, ARRAY['person_id'], false),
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

CREATE OR REPLACE FUNCTION dna.change_subject(t text, img jsonb) RETURNS text
    LANGUAGE sql STABLE
    AS $$
    SELECT CASE
        WHEN t = 'wikitree.tree_private' THEN
            coalesce(nullif(concat_ws(' ', img->>'given_names', img->>'last_name_birth'), ''), img->>'wikitree_id')
        WHEN t = 'wikitree.tree_parent_overrides' THEN 'The parents of ' || (img->>'wikitree_id')
        WHEN t = 'wikitree.person_notes' THEN
            'The note on ' || coalesce(wikitree.tree_wikitree_id((img->>'person_id')::integer, NULL), 'them')
        WHEN t = 'dna.person_tags' THEN 'A tag'
        WHEN t LIKE 'dna.kits%' OR t IN ('dna.matches', 'dna.segments') THEN 'A DNA test'
        ELSE 'Something in it' END
$$;

CREATE OR REPLACE FUNCTION wikitree.move_person(old_person integer, old_private integer, new_person integer) RETURNS void
    LANGUAGE plpgsql
    AS $$
BEGIN
    UPDATE dna.kits SET person_id = new_person, private_id = NULL
     WHERE person_id = old_person OR private_id = old_private;

    INSERT INTO dna.person_tags (tag_id, person_id)
    SELECT tag_id, new_person FROM dna.person_tags
     WHERE person_id = old_person OR private_id = old_private
    ON CONFLICT DO NOTHING;
    DELETE FROM dna.person_tags WHERE person_id = old_person OR private_id = old_private;

    DELETE FROM dna.ancestor_categories d
     WHERE (d.person_id = old_person OR d.private_id = old_private)
       AND EXISTS (SELECT 1 FROM dna.ancestor_categories s
                   WHERE s.person_id = new_person AND lower(s.category) = lower(d.category));
    UPDATE dna.ancestor_categories SET person_id = new_person, private_id = NULL
     WHERE person_id = old_person OR private_id = old_private;

    IF EXISTS (SELECT 1 FROM dna.reconstructions WHERE person_id = new_person) THEN
        DELETE FROM dna.reconstructions WHERE person_id = old_person OR private_id = old_private;
    ELSE
        UPDATE dna.reconstructions SET person_id = new_person, private_id = NULL
         WHERE person_id = old_person OR private_id = old_private;
    END IF;
    IF EXISTS (SELECT 1 FROM dna.tree_checks WHERE person_id = new_person) THEN
        DELETE FROM dna.tree_checks WHERE person_id = old_person OR private_id = old_private;
    ELSE
        UPDATE dna.tree_checks SET person_id = new_person, private_id = NULL
         WHERE person_id = old_person OR private_id = old_private;
    END IF;
    UPDATE dna.tree_check_pairs SET other_person_id = new_person, other_private_id = NULL
     WHERE other_person_id = old_person OR other_private_id = old_private;

    IF EXISTS (SELECT 1 FROM wikitree.tree_parent_overrides WHERE person_id = new_person) THEN
        DELETE FROM wikitree.tree_parent_overrides WHERE person_id = old_person;
    ELSE
        DELETE FROM wikitree.tree_parent_overrides
         WHERE person_id = old_person
           AND (SELECT p.wikitree_id FROM wikitree.person p WHERE p.id = new_person) IN (father, mother);
        UPDATE wikitree.tree_parent_overrides SET person_id = new_person WHERE person_id = old_person;
    END IF;

    -- notes: nothing is lost, so where both have some they are put one after the other
    INSERT INTO wikitree.person_notes AS n (person_id, notes)
    SELECT new_person, x.notes FROM (
        SELECT o.notes FROM wikitree.person_notes o WHERE o.person_id = old_person
        UNION ALL
        SELECT t.notes FROM wikitree.tree_private t WHERE t.id = old_private) x
     WHERE btrim(x.notes, E' \t\r\n') <> ''
    ON CONFLICT (person_id) DO UPDATE SET notes = n.notes || E'\n\n' || excluded.notes
     WHERE n.notes <> excluded.notes;
    DELETE FROM wikitree.person_notes WHERE person_id = old_person;
END $$;

-- One more of the choices: notes, what a survivor in the WikiTree data ends up with (left out:
-- they stay as they are).
CREATE OR REPLACE FUNCTION dna.merge_people(dup text, surv text, choices jsonb) RETURNS jsonb
    LANGUAGE plpgsql
    AS $$
DECLARE
    d record;
    s record;
    surv_person integer;           -- the survivor's person.id, if they are in the WikiTree data
    snap jsonb;
    n jsonb := '{}'::jsonb;
    c integer;
    ps jsonb := coalesce(choices->'private_set', '{}'::jsonb);
    ov jsonb := choices->'override';
    cats jsonb := coalesce(choices->'categories', '{}'::jsonb);
    rec_kept boolean;
    chk_kept boolean;
BEGIN
    IF dup IS NULL OR surv IS NULL OR dup = surv THEN
        RAISE EXCEPTION 'merge: give two different people (got % and %)', dup, surv;
    END IF;
    d := dna.person_ref(dup);
    s := dna.person_ref(surv);
    IF d.private_id IS NULL THEN
        RAISE EXCEPTION 'merge: % is in the WikiTree data; only a private profile can be merged away here (merge WikiTree profiles on WikiTree)', dup;
    END IF;
    IF s.person_id IS NOT NULL THEN
        surv_person := s.person_id;
    END IF;
    IF ps <> '{}'::jsonb AND s.private_id IS NULL THEN
        RAISE EXCEPTION 'merge: % is in the WikiTree data, so its fields cannot be set here', surv;
    END IF;
    IF ov IS NOT NULL AND jsonb_typeof(ov) = 'object' AND s.private_id IS NOT NULL THEN
        RAISE EXCEPTION 'merge: % is private; its parents are set on its own row, not an override', surv;
    END IF;

    -- everything about to change, as it is now
    snap := jsonb_build_object(
      'kits', (SELECT coalesce(jsonb_agg(to_jsonb(k)), '[]') FROM dna.kits k
               WHERE k.person_id IS NOT DISTINCT FROM d.person_id AND k.private_id IS NOT DISTINCT FROM d.private_id),
      'person_tags', (SELECT coalesce(jsonb_agg(to_jsonb(t)), '[]') FROM dna.person_tags t
               WHERE t.person_id IS NOT DISTINCT FROM d.person_id AND t.private_id IS NOT DISTINCT FROM d.private_id),
      'ancestor_categories', (SELECT coalesce(jsonb_agg(to_jsonb(a)), '[]') FROM dna.ancestor_categories a
               WHERE (a.person_id IS NOT DISTINCT FROM d.person_id AND a.private_id IS NOT DISTINCT FROM d.private_id)
                  OR (a.person_id IS NOT DISTINCT FROM s.person_id AND a.private_id IS NOT DISTINCT FROM s.private_id)),
      'reconstructions', (SELECT coalesce(jsonb_agg(to_jsonb(r)), '[]') FROM dna.reconstructions r
               WHERE r.person_id IS NOT DISTINCT FROM d.person_id AND r.private_id IS NOT DISTINCT FROM d.private_id),
      'reconstruction_segments', (SELECT coalesce(jsonb_agg(to_jsonb(rs)), '[]')
               FROM dna.reconstruction_segments rs JOIN dna.reconstructions r USING (reconstruction_id)
               WHERE r.person_id IS NOT DISTINCT FROM d.person_id AND r.private_id IS NOT DISTINCT FROM d.private_id),
      'tree_checks', (SELECT coalesce(jsonb_agg(to_jsonb(t)), '[]') FROM dna.tree_checks t
               WHERE t.person_id IS NOT DISTINCT FROM d.person_id AND t.private_id IS NOT DISTINCT FROM d.private_id),
      'tree_check_pairs', (SELECT coalesce(jsonb_agg(to_jsonb(p)), '[]') FROM dna.tree_check_pairs p
               WHERE p.other = dup OR p.tree_check_id IN (
                   SELECT t.tree_check_id FROM dna.tree_checks t
                   WHERE t.person_id IS NOT DISTINCT FROM d.person_id AND t.private_id IS NOT DISTINCT FROM d.private_id)),
      'tree_private', (SELECT coalesce(jsonb_agg(to_jsonb(t)), '[]') FROM wikitree.tree_private t
               WHERE t.wikitree_id IN (dup, surv) OR t.father = dup OR t.mother = dup),
      'tree_parent_overrides', (SELECT coalesce(jsonb_agg(to_jsonb(o)), '[]') FROM wikitree.tree_parent_overrides o
               WHERE o.wikitree_id = surv OR o.person_id = surv_person OR o.father = dup OR o.mother = dup),
      'person_notes', (SELECT coalesce(jsonb_agg(to_jsonb(x)), '[]') FROM wikitree.person_notes x
               WHERE x.person_id = surv_person),
      'documented_tie', (SELECT coalesce(jsonb_agg(to_jsonb(t)), '[]') FROM wikitree.documented_tie t
               WHERE dup IN (t.from_wikitree, t.to_wikitree)));

    -- kits: their site rows, matches and segments are keyed on kit_id and follow
    UPDATE dna.kits SET person_id = s.person_id, private_id = s.private_id
     WHERE person_id IS NOT DISTINCT FROM d.person_id AND private_id IS NOT DISTINCT FROM d.private_id;
    GET DIAGNOSTICS c = ROW_COUNT; n := n || jsonb_build_object('kits', c);

    -- tags: the survivor ends up with both sets
    INSERT INTO dna.person_tags (tag_id, person_id, private_id)
    SELECT tag_id, s.person_id, s.private_id FROM dna.person_tags
     WHERE person_id IS NOT DISTINCT FROM d.person_id AND private_id IS NOT DISTINCT FROM d.private_id
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS c = ROW_COUNT; n := n || jsonb_build_object('tags', c);
    DELETE FROM dna.person_tags
     WHERE person_id IS NOT DISTINCT FROM d.person_id AND private_id IS NOT DISTINCT FROM d.private_id;

    -- categories: where both have one, the chosen row stays and the other goes
    DELETE FROM dna.ancestor_categories sa
     WHERE sa.person_id IS NOT DISTINCT FROM s.person_id AND sa.private_id IS NOT DISTINCT FROM s.private_id
       AND cats->>lower(sa.category) = 'duplicate'
       AND EXISTS (SELECT 1 FROM dna.ancestor_categories da
                   WHERE da.person_id IS NOT DISTINCT FROM d.person_id AND da.private_id IS NOT DISTINCT FROM d.private_id
                     AND lower(da.category) = lower(sa.category));
    DELETE FROM dna.ancestor_categories da
     WHERE da.person_id IS NOT DISTINCT FROM d.person_id AND da.private_id IS NOT DISTINCT FROM d.private_id
       AND EXISTS (SELECT 1 FROM dna.ancestor_categories sa
                   WHERE sa.person_id IS NOT DISTINCT FROM s.person_id AND sa.private_id IS NOT DISTINCT FROM s.private_id
                     AND lower(sa.category) = lower(da.category));
    UPDATE dna.ancestor_categories SET person_id = s.person_id, private_id = s.private_id
     WHERE person_id IS NOT DISTINCT FROM d.person_id AND private_id IS NOT DISTINCT FROM d.private_id;
    GET DIAGNOSTICS c = ROW_COUNT; n := n || jsonb_build_object('categories', c);

    -- one reconstruction and one tree check per person: the survivor's stays if it has one
    rec_kept := EXISTS (SELECT 1 FROM dna.reconstructions
                        WHERE person_id IS NOT DISTINCT FROM s.person_id AND private_id IS NOT DISTINCT FROM s.private_id);
    IF rec_kept THEN
        DELETE FROM dna.reconstructions
         WHERE person_id IS NOT DISTINCT FROM d.person_id AND private_id IS NOT DISTINCT FROM d.private_id;
        GET DIAGNOSTICS c = ROW_COUNT; n := n || jsonb_build_object('reconstructions_dropped', c);
    ELSE
        UPDATE dna.reconstructions SET person_id = s.person_id, private_id = s.private_id
         WHERE person_id IS NOT DISTINCT FROM d.person_id AND private_id IS NOT DISTINCT FROM d.private_id;
        GET DIAGNOSTICS c = ROW_COUNT; n := n || jsonb_build_object('reconstructions_moved', c);
    END IF;
    chk_kept := EXISTS (SELECT 1 FROM dna.tree_checks
                        WHERE person_id IS NOT DISTINCT FROM s.person_id AND private_id IS NOT DISTINCT FROM s.private_id);
    IF chk_kept THEN
        DELETE FROM dna.tree_checks
         WHERE person_id IS NOT DISTINCT FROM d.person_id AND private_id IS NOT DISTINCT FROM d.private_id;
        GET DIAGNOSTICS c = ROW_COUNT; n := n || jsonb_build_object('tree_checks_dropped', c);
    ELSE
        UPDATE dna.tree_checks SET person_id = s.person_id, private_id = s.private_id
         WHERE person_id IS NOT DISTINCT FROM d.person_id AND private_id IS NOT DISTINCT FROM d.private_id;
        GET DIAGNOSTICS c = ROW_COUNT; n := n || jsonb_build_object('tree_checks_moved', c);
    END IF;

    -- other people's tree checks that name the duplicate now name the survivor (where a check
    -- already has a row for the survivor, that one stays)
    DELETE FROM dna.tree_check_pairs p
     WHERE p.other = dup
       AND EXISTS (SELECT 1 FROM dna.tree_check_pairs q WHERE q.tree_check_id = p.tree_check_id AND q.other = surv);
    UPDATE dna.tree_check_pairs
       SET other = surv, other_person_id = s.person_id, other_private_id = s.private_id
     WHERE other = dup;
    GET DIAGNOSTICS c = ROW_COUNT; n := n || jsonb_build_object('tree_check_pairs', c);

    -- children: private rows and overrides that name the duplicate as a parent
    UPDATE wikitree.tree_private
       SET father = CASE WHEN father = dup THEN surv ELSE father END,
           mother = CASE WHEN mother = dup THEN surv ELSE mother END
     WHERE dup IN (father, mother);
    GET DIAGNOSTICS c = ROW_COUNT; n := n || jsonb_build_object('private_children', c);
    UPDATE wikitree.tree_parent_overrides
       SET father = CASE WHEN father = dup THEN surv ELSE father END,
           mother = CASE WHEN mother = dup THEN surv ELSE mother END
     WHERE dup IN (father, mother);
    GET DIAGNOSTICS c = ROW_COUNT; n := n || jsonb_build_object('override_children', c);

    -- the duplicate's own row goes
    DELETE FROM wikitree.tree_private WHERE id = d.private_id;

    UPDATE wikitree.documented_tie
       SET from_wikitree = CASE WHEN from_wikitree = dup THEN surv ELSE from_wikitree END,
           to_wikitree = CASE WHEN to_wikitree = dup THEN surv ELSE to_wikitree END
     WHERE dup IN (from_wikitree, to_wikitree);
    GET DIAGNOSTICS c = ROW_COUNT; n := n || jsonb_build_object('documented_ties', c);

    -- the survivor's own fields, as chosen
    IF ps <> '{}'::jsonb THEN
        UPDATE wikitree.tree_private SET
            given_names     = CASE WHEN ps ? 'given_names' THEN ps->>'given_names' ELSE given_names END,
            last_name_birth = CASE WHEN ps ? 'last_name_birth' THEN ps->>'last_name_birth' ELSE last_name_birth END,
            suffix          = CASE WHEN ps ? 'suffix' THEN ps->>'suffix' ELSE suffix END,
            gender          = CASE WHEN ps ? 'gender' THEN (ps->>'gender')::char(1) ELSE gender END,
            birth_year      = CASE WHEN ps ? 'birth_year' THEN (ps->>'birth_year')::smallint ELSE birth_year END,
            is_living       = CASE WHEN ps ? 'is_living' THEN coalesce((ps->>'is_living')::boolean, is_living) ELSE is_living END,
            father          = CASE WHEN ps ? 'father' THEN ps->>'father' ELSE father END,
            mother          = CASE WHEN ps ? 'mother' THEN ps->>'mother' ELSE mother END,
            notes           = CASE WHEN ps ? 'notes' THEN ps->>'notes' ELSE notes END
         WHERE id = s.private_id;
        n := n || jsonb_build_object('fields_set', (SELECT jsonb_agg(k) FROM jsonb_object_keys(ps) k));
    END IF;
    IF ov IS NOT NULL AND jsonb_typeof(ov) = 'object' THEN
        INSERT INTO wikitree.tree_parent_overrides (person_id, wikitree_id, father, mother, note)
        VALUES (surv_person, surv, nullif(ov->>'father', ''), nullif(ov->>'mother', ''),
                coalesce(nullif(ov->>'note', ''), 'merged ' || dup || ' into ' || surv))
        ON CONFLICT (person_id) DO UPDATE
           SET father = excluded.father, mother = excluded.mother, note = excluded.note;
        n := n || jsonb_build_object('override_set', true);
    END IF;

    IF nullif(choices->>'notes', '') IS NOT NULL AND s.private_id IS NULL THEN
        INSERT INTO wikitree.person_notes (person_id, notes)
        VALUES (surv_person, choices->>'notes')
        ON CONFLICT (person_id) DO UPDATE SET notes = excluded.notes;
        n := n || jsonb_build_object('notes_set', true);
    END IF;

    n := n || jsonb_build_object('reconstruction_kept', rec_kept, 'tree_check_kept', chk_kept);
    INSERT INTO dna.person_merges (duplicate, survivor, choices, summary, before)
    VALUES (dup, surv, choices, n, snap)
    RETURNING jsonb_build_object('merge_id', merge_id, 'merged_at', merged_at) || n INTO n;
    RETURN n;
END $$;
