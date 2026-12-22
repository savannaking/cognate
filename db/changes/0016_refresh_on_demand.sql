--liquibase formatted sql

--changeset cognate:0016-1-refresh-on-demand splitStatements:false stripComments:false
--comment: People from WikiTree are refreshed only when somebody asks; drop a daily refresh still waiting
DELETE FROM wikitree.fetch_jobs WHERE reason = 'daily' AND state IN ('queued', 'running');
