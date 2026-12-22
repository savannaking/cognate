--liquibase formatted sql

--changeset cognate:0007-1-tree-check-state splitStatements:false stripComments:false
--comment: A tree check runs in the background, so its row says when it started and whether it is still going

-- The simulation takes minutes, which is longer than a web request waits, so dna-api starts
-- it and answers at once: the row is written when the run starts (state 'running') and
-- written over with its pairs when it finishes. A page can then say "started at ..." and show
-- the result whenever it is next loaded.
--
-- The pairs of the run before are left alone until a new run succeeds, so the last good
-- result stays readable while another is going.
ALTER TABLE dna.tree_checks ADD COLUMN started_at timestamp with time zone;
ALTER TABLE dna.tree_checks ADD COLUMN state text NOT NULL DEFAULT 'done'
    CHECK (state IN ('running', 'done', 'failed'));
ALTER TABLE dna.tree_checks ADD COLUMN error text;    -- why a 'failed' run stopped

COMMENT ON COLUMN dna.tree_checks.checked_at IS
    'when the last run that stored pairs finished; started_at is when the current one began';
