--liquibase formatted sql

--changeset cognate:0014-1-private-people-on-wikitree splitStatements:false stripComments:false
--comment: What WikiTree says about private people, for someone signed in to WikiTree

-- Signed in to WikiTree, a person can read the profiles of living relatives that list them as
-- trusted. Those are kept as private people. A private row that came from WikiTree, or was
-- matched to a profile there, says so here:
ALTER TABLE wikitree.tree_private
    ADD COLUMN wt_id     integer UNIQUE,    -- the profile's number on WikiTree
    ADD COLUMN wt_father integer,           -- its parents' numbers there
    ADD COLUMN wt_mother integer,
    ADD COLUMN wt_maybe  integer,           -- entered here under a made-up ID as the parent of
                                            -- someone whose parent on WikiTree is this profile
    ADD COLUMN wt_said   jsonb;             -- the details WikiTree last gave: what differs from
                                            -- them was entered here, and is left alone

ALTER TABLE wikitree.fetch_jobs DROP CONSTRAINT fetch_jobs_reason_check;
ALTER TABLE wikitree.fetch_jobs ADD CONSTRAINT fetch_jobs_reason_check
    CHECK (reason IN ('added', 'daily', 'button', 'signed_in'));

--changeset cognate:0014-2-save-people splitStatements:false stripComments:false
--comment: Saving profiles where some are of living people, who are kept as private people

-- wikitree.save_profiles for everyone but the living, who go into tree_private (unless they are
-- in wikitree.person already). Same arguments and result.
CREATE FUNCTION wikitree.save_people(profiles jsonb, moved jsonb, asked jsonb) RETURNS jsonb
    LANGUAGE plpgsql
    AS $$
DECLARE
    p jsonb;
    pid integer;
    wt text;
    t wikitree.tree_private;
    was wikitree.tree_private;
    said jsonb;
    living jsonb := '[]';
    others jsonb := '[]';
    result jsonb;
    n_added integer := 0;
    n_changed integer := 0;
BEGIN
    UPDATE wikitree.tree_private x SET
        wt_id     = CASE WHEN EXISTS (SELECT 1 FROM wikitree.tree_private y WHERE y.wt_id = (moved->>x.wt_id::text)::integer)
                         THEN x.wt_id ELSE coalesce((moved->>x.wt_id::text)::integer, x.wt_id) END,
        wt_father = coalesce((moved->>x.wt_father::text)::integer, x.wt_father),
        wt_mother = coalesce((moved->>x.wt_mother::text)::integer, x.wt_mother),
        wt_maybe  = coalesce((moved->>x.wt_maybe::text)::integer, x.wt_maybe)
     WHERE moved ?| ARRAY[x.wt_id::text, x.wt_father::text, x.wt_mother::text, x.wt_maybe::text];

    FOR p IN SELECT * FROM jsonb_array_elements(profiles) LOOP
        pid := (p->>'id')::integer;
        wt := p->>'wikitree_id';

        -- Entered here under a made-up ID, as the same parent of the same person and with the
        -- same surname: they are this profile, and take its ID.
        SELECT * INTO t FROM wikitree.tree_private x
         WHERE x.wt_maybe = pid AND x.placeholder AND x.wt_id IS NULL
           AND lower(x.last_name_birth) = lower(p->>'last_name_birth')
           AND NOT EXISTS (SELECT 1 FROM wikitree.tree_private y WHERE lower(y.wikitree_id) = lower(wt) OR y.wt_id = pid)
           AND NOT EXISTS (SELECT 1 FROM wikitree.person y WHERE y.id = pid)
         ORDER BY x.id LIMIT 1;
        IF t.id IS NOT NULL THEN
            UPDATE wikitree.tree_private SET wikitree_id = wt, wt_id = pid WHERE id = t.id;
            PERFORM wikitree.follow_wikitree_id(t.wikitree_id, wt);
        END IF;

        IF coalesce((p->>'is_living')::boolean, false)
           AND NOT EXISTS (SELECT 1 FROM wikitree.person x WHERE x.id = pid) THEN
            living := living || jsonb_build_array(p);
        ELSE
            others := others || jsonb_build_array(p);
            -- someone WikiTree gave as living has died: a stand-in now, which the profile replaces
            IF NOT coalesce((p->>'is_living')::boolean, true) THEN
                UPDATE wikitree.tree_private SET is_living = false WHERE wt_id = pid AND is_living;
            END IF;
        END IF;

        -- the parents entered here for them, under made-up IDs, may be their parents there
        UPDATE wikitree.tree_private x
           SET wt_maybe = CASE WHEN x.wikitree_id = c.father THEN (p->>'father_id')::integer
                               ELSE (p->>'mother_id')::integer END
          FROM wikitree.tree_private c
         WHERE (c.wt_id = pid OR lower(c.wikitree_id) = lower(wt))
           AND x.placeholder AND x.wt_id IS NULL AND x.wikitree_id IN (c.father, c.mother);
    END LOOP;

    result := wikitree.save_profiles(others, moved, asked);

    FOR p IN SELECT * FROM jsonb_array_elements(living) LOOP
        pid := (p->>'id')::integer;
        wt := p->>'wikitree_id';
        said := jsonb_strip_nulls(jsonb_build_object(
            'given_names', coalesce(nullif(p->>'given_names', ''), p->>'preferred_name'),
            'last_name_birth', p->>'last_name_birth', 'suffix', p->>'suffix', 'gender', p->>'gender',
            'birth_year', nullif(left(p->>'birth_date', 4), '0000')));
        SELECT * INTO was FROM wikitree.tree_private x
         WHERE x.wt_id = pid OR lower(x.wikitree_id) = lower(wt) ORDER BY x.wt_id = pid DESC NULLS LAST LIMIT 1;
        IF was.id IS NULL THEN
            INSERT INTO wikitree.tree_private (wikitree_id, wt_id) VALUES (wt, pid) RETURNING * INTO was;
            n_added := n_added + 1;
        ELSIF was.wikitree_id <> wt AND NOT EXISTS (SELECT 1 FROM wikitree.tree_private x WHERE x.wikitree_id = wt) THEN
            UPDATE wikitree.tree_private SET wikitree_id = wt WHERE id = was.id;
            PERFORM wikitree.follow_wikitree_id(was.wikitree_id, wt);
        END IF;
        UPDATE wikitree.tree_private x SET
            given_names     = CASE WHEN x.given_names IS NULL OR x.given_names = x.wt_said->>'given_names'
                                   THEN coalesce(said->>'given_names', x.given_names) ELSE x.given_names END,
            last_name_birth = CASE WHEN x.last_name_birth IS NULL OR x.last_name_birth = x.wt_said->>'last_name_birth'
                                   THEN coalesce(said->>'last_name_birth', x.last_name_birth) ELSE x.last_name_birth END,
            suffix          = CASE WHEN x.suffix IS NULL OR x.suffix = x.wt_said->>'suffix'
                                   THEN coalesce(said->>'suffix', x.suffix) ELSE x.suffix END,
            gender          = CASE WHEN x.gender IS NULL OR x.gender = x.wt_said->>'gender'
                                   THEN coalesce((said->>'gender')::character(1), x.gender) ELSE x.gender END,
            birth_year      = CASE WHEN x.birth_year IS NULL OR x.birth_year::text = ltrim(x.wt_said->>'birth_year', '0')
                                   THEN coalesce((said->>'birth_year')::smallint, x.birth_year) ELSE x.birth_year END,
            wt_id = pid, wt_maybe = NULL, wt_said = said,
            wt_father = CASE WHEN p ? 'father_id' THEN (p->>'father_id')::integer ELSE x.wt_father END,
            wt_mother = CASE WHEN p ? 'mother_id' THEN (p->>'mother_id')::integer ELSE x.wt_mother END
         WHERE x.id = was.id RETURNING * INTO t;
        IF was.wt_said IS NOT NULL AND was.wt_said <> said THEN n_changed := n_changed + 1; END IF;
    END LOOP;

    -- Parents of private people, where none was entered here.
    UPDATE wikitree.tree_private c SET
        father = coalesce(c.father, (SELECT f.wikitree_id FROM wikitree.tree_private f WHERE f.wt_id = c.wt_father),
                          (SELECT f.wikitree_id FROM wikitree.person f WHERE f.id = c.wt_father)),
        mother = coalesce(c.mother, (SELECT m.wikitree_id FROM wikitree.tree_private m WHERE m.wt_id = c.wt_mother),
                          (SELECT m.wikitree_id FROM wikitree.person m WHERE m.id = c.wt_mother))
     WHERE (c.father IS NULL AND (EXISTS (SELECT 1 FROM wikitree.tree_private f WHERE f.wt_id = c.wt_father)
                                  OR EXISTS (SELECT 1 FROM wikitree.person f WHERE f.id = c.wt_father)))
        OR (c.mother IS NULL AND (EXISTS (SELECT 1 FROM wikitree.tree_private m WHERE m.wt_id = c.wt_mother)
                                  OR EXISTS (SELECT 1 FROM wikitree.person m WHERE m.id = c.wt_mother)));

    -- A living parent of someone who has died is a private person, so their child in
    -- wikitree.person reaches them by an override.
    INSERT INTO wikitree.tree_parent_overrides AS o (person_id, wikitree_id, father, mother, note)
    SELECT c.id, c.wikitree_id, f.wikitree_id, m.wikitree_id, 'a living parent, from WikiTree'
      FROM wikitree.person c
      LEFT JOIN wikitree.tree_private f ON f.wt_id = c.father_id AND NOT EXISTS (SELECT 1 FROM wikitree.person x WHERE x.id = c.father_id)
      LEFT JOIN wikitree.tree_private m ON m.wt_id = c.mother_id AND NOT EXISTS (SELECT 1 FROM wikitree.person x WHERE x.id = c.mother_id)
     WHERE (c.father_id IN (SELECT wt_id FROM wikitree.tree_private) OR c.mother_id IN (SELECT wt_id FROM wikitree.tree_private))
       AND (f.id IS NOT NULL OR m.id IS NOT NULL)
    ON CONFLICT (person_id) DO UPDATE SET father = coalesce(o.father, EXCLUDED.father), mother = coalesce(o.mother, EXCLUDED.mother)
     WHERE (o.father IS NULL AND EXCLUDED.father IS NOT NULL) OR (o.mother IS NULL AND EXCLUDED.mother IS NOT NULL);

    RETURN result || jsonb_build_object('added', (result->>'added')::integer + n_added,
                                        'changed', (result->>'changed')::integer + n_changed);
END $$;
