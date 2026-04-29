-- ============================================================
-- 01_extensions.sql
-- Bootstraps the extensions we rely on. Runs once on first DB
-- container start (Postgres reads /docker-entrypoint-initdb.d).
-- ============================================================

CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS postgis_topology;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
