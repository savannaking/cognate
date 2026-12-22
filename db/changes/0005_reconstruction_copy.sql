--liquibase formatted sql

--changeset cognate:0005-1-copy splitStatements:false stripComments:false
--comment: Which of the tester's two copies a segment sits on, and the side a copy can carry

-- A tested child says which copy of a chromosome a segment sits on, with no raw files and no
-- tree reasoning: the child inherited one copy from the tester, so a match who shares a
-- stretch with the tester and with the child is on that copy, and a match compared with the
-- child who does not share it there is on the other one. Once one segment at a locus has a
-- side from the walk, every other segment there inherits it from its copy, and a segment on
-- the opposite copy came through the other parent. That last part is the first negative
-- evidence the reconstruction has.
--
-- 'transmitted' and 'untransmitted' are named from the reference child's point of view and
-- mean nothing without them, so the child's kit is recorded beside the copy.
ALTER TABLE dna.reconstruction_segments ADD COLUMN copy TEXT;
ALTER TABLE dna.reconstruction_segments ADD COLUMN reference_kit_id INTEGER
    REFERENCES dna.kits(kit_id);
ALTER TABLE dna.reconstruction_segments ADD CONSTRAINT reconstruction_segments_copy_check
    CHECK ((copy IS NULL AND reference_kit_id IS NULL)
           OR (copy IN ('transmitted', 'untransmitted') AND reference_kit_id IS NOT NULL));

ALTER TABLE dna.reconstruction_segments DROP CONSTRAINT reconstruction_segments_method_check;
ALTER TABLE dna.reconstruction_segments ADD CONSTRAINT reconstruction_segments_method_check
    CHECK (method IN ('parent', 'named', 'triangulated', 'copy'));
