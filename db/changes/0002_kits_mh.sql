--liquibase formatted sql

--changeset cognate:0002-1-kits-mh splitStatements:false stripComments:false
--comment: MyHeritage kits get their own table (kits_mh, its MyHeritage ID), like the other sites
--preconditions onFail:HALT
--precondition-sql-check expectedResult:0 SELECT count(*) FROM dna.kits_mh

-- kits_mh keeps just the MyHeritage ID, and is tied to its site the way the other site tables
-- are: a site column and a foreign key on (kit_id, site).
DROP VIEW dna.kit_list;
DROP TABLE dna.kits_mh;
DROP FUNCTION dna.kits_other_check();

CREATE TABLE dna.kits_mh (
    kit_id integer PRIMARY KEY,
    site   text NOT NULL DEFAULT 'MyHeritage' CHECK (site = 'MyHeritage'),
    mh_id  text,          -- the tester's MyHeritage DNA kit ID
    FOREIGN KEY (kit_id, site) REFERENCES dna.kits (kit_id, site) ON DELETE CASCADE
);

CREATE VIEW dna.kit_list AS
SELECT k.kit_id, k.site, k.person_id, k.private_id,
       g.ged_id, g.exclude_via,
       a.ancestry_id,
       f.ftdna_kit,
       m.mh_id,
       coalesce(t.y_haplogroup, f.y_haplogroup) AS y_haplogroup,
       coalesce(t.mt_haplogroup, f.mt_haplogroup) AS mt_haplogroup,
       k.notes, k.created_at, k.updated_at, k.managed
FROM dna.kits k
LEFT JOIN dna.kits_gedmatch g USING (kit_id)
LEFT JOIN dna.kits_ancestry a USING (kit_id)
LEFT JOIN dna.kits_23andme t USING (kit_id)
LEFT JOIN dna.kits_ftdna f USING (kit_id)
LEFT JOIN dna.kits_mh m USING (kit_id);

-- Every kit is on a site.
ALTER TABLE dna.kits ADD CONSTRAINT kits_site_required CHECK (site IS NOT NULL) NOT VALID;
