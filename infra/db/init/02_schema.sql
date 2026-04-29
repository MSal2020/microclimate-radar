-- ============================================================
-- 02_schema.sql
-- Core tables. We keep things narrow & typed; one row per
-- (station, variable, timestamp). Hypertables let Timescale
-- shard old data and run fast time-bucketed aggregates.
-- ============================================================

-- ---------- Reference: weather stations ----------
CREATE TABLE IF NOT EXISTS stations (
    id           TEXT PRIMARY KEY,         -- NEA station_id, e.g. "S109"
    name         TEXT NOT NULL,
    location     GEOGRAPHY(POINT, 4326) NOT NULL,
    -- Which variables this station reports. Populated lazily by the
    -- ingestion worker so we know who provides what.
    variables    TEXT[] NOT NULL DEFAULT '{}',
    first_seen   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS stations_location_gix ON stations USING GIST (location);

-- ---------- Time-series: raw readings ----------
-- One narrow table for all scalar variables keeps ingest simple
-- and lets us add new vars without migrations.
CREATE TABLE IF NOT EXISTS station_readings (
    ts          TIMESTAMPTZ      NOT NULL,
    station_id  TEXT             NOT NULL,
    variable    TEXT             NOT NULL,  -- 'air_temperature' | 'rainfall' | 'humidity' | 'wind_speed' | 'wind_direction'
    value       DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (station_id, variable, ts)
);

SELECT create_hypertable(
    'station_readings', 'ts',
    chunk_time_interval => INTERVAL '1 day',
    if_not_exists       => TRUE
);

CREATE INDEX IF NOT EXISTS station_readings_var_ts
    ON station_readings (variable, ts DESC);

-- Drop chunks older than 60 days from the hot store (we offload to
-- blob storage for ML training before they vanish).
SELECT add_retention_policy('station_readings', INTERVAL '60 days', if_not_exists => TRUE);

-- ---------- Time-series: lightning strikes ----------
CREATE TABLE IF NOT EXISTS lightning_strikes (
    ts          TIMESTAMPTZ NOT NULL,
    location    GEOGRAPHY(POINT, 4326) NOT NULL,
    type        TEXT,           -- 'C' (cloud) or 'G' (ground), per NEA schema
    description TEXT
);
SELECT create_hypertable(
    'lightning_strikes', 'ts',
    chunk_time_interval => INTERVAL '1 day',
    if_not_exists       => TRUE
);
CREATE INDEX IF NOT EXISTS lightning_loc_gix ON lightning_strikes USING GIST (location);
SELECT add_retention_policy('lightning_strikes', INTERVAL '30 days', if_not_exists => TRUE);

-- ---------- Time-series: NEA's own 2-hour area forecasts ----------
-- Used as a baseline + fallback when our nowcaster disagrees wildly.
CREATE TABLE IF NOT EXISTS area_forecasts (
    ts            TIMESTAMPTZ NOT NULL,    -- forecast issuance time
    valid_from    TIMESTAMPTZ NOT NULL,
    valid_to      TIMESTAMPTZ NOT NULL,
    area_name     TEXT        NOT NULL,
    area_location GEOGRAPHY(POINT, 4326) NOT NULL,
    forecast      TEXT        NOT NULL,    -- e.g. "Thundery Showers"
    PRIMARY KEY (ts, area_name)
);
SELECT create_hypertable('area_forecasts', 'ts',
    chunk_time_interval => INTERVAL '7 days', if_not_exists => TRUE);

-- ---------- Reference: parks / outdoor venues ----------
CREATE TABLE IF NOT EXISTS parks (
    id             SERIAL PRIMARY KEY,
    name           TEXT NOT NULL,
    category       TEXT,                   -- 'park' | 'sports_facility' | 'playground' | 'beach'
    geom           GEOGRAPHY(GEOMETRY, 4326) NOT NULL,
    centroid       GEOGRAPHY(POINT, 4326) NOT NULL,
    source         TEXT,                   -- 'onemap_theme:nationalparks' etc.
    raw_attributes JSONB NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS parks_geom_gix     ON parks USING GIST (geom);
CREATE INDEX IF NOT EXISTS parks_centroid_gix ON parks USING GIST (centroid);
CREATE INDEX IF NOT EXISTS parks_name_trgm    ON parks USING GIN (name gin_trgm_ops);

-- ---------- Derived: 1km rainfall grid frames ----------
-- The interpolated grid the nowcaster consumes/produces. Stored as
-- compact bytea (uint8 PNG-encoded) plus metadata.
CREATE TABLE IF NOT EXISTS rain_grid_frames (
    ts        TIMESTAMPTZ NOT NULL,
    kind      TEXT        NOT NULL,        -- 'observed' | 'forecast'
    lead_min  INT         NOT NULL DEFAULT 0,   -- 0 for observed; minutes ahead for forecast
    width     INT         NOT NULL,
    height    INT         NOT NULL,
    bbox      GEOMETRY(POLYGON, 4326) NOT NULL,
    -- mm/h, scaled to uint8 with `scale` (mm/h per unit)
    scale     DOUBLE PRECISION NOT NULL DEFAULT 0.5,
    data      BYTEA       NOT NULL,
    model     TEXT,                                -- 'idw' | 'optical_flow' | 'convlstm_v1' ...
    PRIMARY KEY (ts, kind, lead_min, model)
);
SELECT create_hypertable('rain_grid_frames', 'ts',
    chunk_time_interval => INTERVAL '1 day', if_not_exists => TRUE);
SELECT add_retention_policy('rain_grid_frames', INTERVAL '14 days', if_not_exists => TRUE);

-- ---------- Continuous aggregate: 5-min station means ----------
-- Used by the API "history" endpoint and by the gridding step so
-- we don't recompute on every request.
CREATE MATERIALIZED VIEW IF NOT EXISTS station_readings_5m
WITH (timescaledb.continuous) AS
SELECT
    time_bucket('5 minutes', ts) AS bucket,
    station_id,
    variable,
    AVG(value) AS value
FROM station_readings
GROUP BY bucket, station_id, variable
WITH NO DATA;

SELECT add_continuous_aggregate_policy('station_readings_5m',
    start_offset      => INTERVAL '1 day',
    end_offset        => INTERVAL '5 minutes',
    schedule_interval => INTERVAL '5 minutes',
    if_not_exists     => TRUE);
