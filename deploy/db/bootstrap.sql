-- One-time database bootstrap, run as a PostgreSQL superuser in the target database.
-- Creates the login roles with the passwords passed as psql variables, the definer role, and the extensions.
-- Idempotent: re-running updates passwords and leaves existing objects alone.
-- Variables: migrator_pw api_pw worker_pw ingest_pw retention_pw scheduler_pw dbname
\set ON_ERROR_STOP on

SELECT format('CREATE ROLE %I LOGIN', r) FROM unnest(ARRAY[
    'rfa_migrator', 'rfa_api', 'rfa_worker', 'rfa_ingest', 'rfa_retention', 'rfa_scheduler']) AS r
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) \gexec
SELECT 'CREATE ROLE rfa_definer NOLOGIN BYPASSRLS'
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rfa_definer') \gexec

ALTER ROLE rfa_migrator  PASSWORD :'migrator_pw';
ALTER ROLE rfa_api       PASSWORD :'api_pw'       NOBYPASSRLS;
ALTER ROLE rfa_worker    PASSWORD :'worker_pw'    NOBYPASSRLS;
ALTER ROLE rfa_scheduler PASSWORD :'scheduler_pw' NOBYPASSRLS;
-- Bulk load and retention run outside any user's unit scope; their grants are narrow (see 0001_schema.sql).
ALTER ROLE rfa_ingest    PASSWORD :'ingest_pw'    BYPASSRLS;
ALTER ROLE rfa_retention PASSWORD :'retention_pw' BYPASSRLS;

-- The migrator owns the schema objects and hands the SECURITY DEFINER functions to rfa_definer.
GRANT rfa_definer TO rfa_migrator;
ALTER DATABASE :"dbname" OWNER TO rfa_migrator;
GRANT USAGE, CREATE ON SCHEMA public TO rfa_migrator, rfa_definer;

-- pgvector is not a trusted extension, so a superuser creates it.
CREATE EXTENSION IF NOT EXISTS vector;
