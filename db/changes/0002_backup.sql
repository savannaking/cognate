--liquibase formatted sql

--changeset cognate:0002-1-backup-state splitStatements:false stripComments:false
--comment: When a backup was last saved, and the tree that the last restore replaced
CREATE TABLE dna.backup_state (
    only_one          boolean PRIMARY KEY DEFAULT true CHECK (only_one),
    saved_at          timestamp with time zone,
    replaced_at       timestamp with time zone,
    replaced_saved_at timestamp with time zone,     -- its saved_at, for when it is put back
    replaced_counts   jsonb,
    replaced_file     bytea,                        -- a backup of it (dna_api/backup.py)
    CHECK (num_nulls(replaced_at, replaced_counts, replaced_file) IN (0, 3))
);
-- it is compressed already
ALTER TABLE dna.backup_state ALTER COLUMN replaced_file SET STORAGE EXTERNAL;
