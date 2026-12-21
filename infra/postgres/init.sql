-- PostgreSQL 16 + pgvector Initialization for Multi Agent Ops Crew
-- Creates least-privilege runtime role (maoc_app), vector extension, and separate Langfuse DB.

CREATE EXTENSION IF NOT EXISTS vector;

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'maoc_app') THEN
        CREATE ROLE maoc_app WITH LOGIN PASSWORD 'CHANGE_ME_APP_PASSWORD';
    END IF;
END
$$;

SELECT 'CREATE DATABASE langfuse'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'langfuse')\gexec

GRANT CONNECT ON DATABASE maoc TO maoc_app;
GRANT USAGE ON SCHEMA public TO maoc_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO maoc_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO maoc_app;
