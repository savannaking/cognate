--liquibase formatted sql

--changeset cognate:0013-1-go-on-past-four-generations splitStatements:false stripComments:false
--comment: Ancestors used to be fetched four generations deep; a refresh now takes every line to its end
INSERT INTO wikitree.fetch_jobs (kind, reason)
SELECT 'refresh', 'daily' WHERE EXISTS (SELECT 1 FROM wikitree.person)
ON CONFLICT DO NOTHING;
