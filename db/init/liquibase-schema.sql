-- Run once by the postgres image, when it creates the database: Liquibase makes its own
-- tables but not the schema they go in.
CREATE SCHEMA IF NOT EXISTS liquibase;
