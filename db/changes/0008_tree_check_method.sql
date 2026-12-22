--liquibase formatted sql

--changeset cognate:0008-1-tree-check-method splitStatements:false stripComments:false
--comment: How a stored tree check was produced: the full simulation, or the quick table lookup
ALTER TABLE dna.tree_checks
    ADD COLUMN method text NOT NULL DEFAULT 'simulated'
        CHECK (method IN ('simulated', 'quick'));

COMMENT ON COLUMN dna.tree_checks.method IS
    'simulated: inheritance simulated down this person''s own tree (minutes, '
    'uses the recorded sexes and judges the X too). quick: each pair read off the '
    'relationship table and the lines added together (seconds, '
    'autosomes only, sexes averaged over).';
