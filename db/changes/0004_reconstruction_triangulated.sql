--liquibase formatted sql

--changeset cognate:0004-1-triangulated splitStatements:false stripComments:false
--comment: A third way a segment gets assigned: another match on only one of the lines at a fork

-- Where a match's lines part (say a match is both the half brother and the first cousin of
-- the tester's grandmother, so above her one line goes to her father, the other to her mother), a
-- third person who shares that stretch with both of them and sits on only one of those lines
-- says which way it came. That is triangulation, so it is its own method rather than 'named'.
ALTER TABLE dna.reconstruction_segments DROP CONSTRAINT reconstruction_segments_method_check;
ALTER TABLE dna.reconstruction_segments ADD CONSTRAINT reconstruction_segments_method_check
    CHECK (method IN ('parent', 'named', 'triangulated'));
