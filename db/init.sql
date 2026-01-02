CREATE EXTENSION IF NOT EXISTS timescaledb;

-- Print-level metadata / outcomes
CREATE TABLE IF NOT EXISTS jobs (
  job_id      UUID PRIMARY KEY,
  printer     TEXT        NOT NULL,
  start_time  TIMESTAMPTZ NOT NULL,
  end_time    TIMESTAMPTZ NULL,
  status      TEXT        NULL,
  filename    TEXT        NULL,
  metadata    JSONB       NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS jobs_printer_start_idx ON jobs (printer, start_time DESC);

-- Time-series metrics
CREATE TABLE IF NOT EXISTS metrics (
  time        TIMESTAMPTZ NOT NULL,
  printer     TEXT        NOT NULL,
  job_id      UUID        NULL,
  metric      TEXT        NOT NULL,
  value       DOUBLE PRECISION NULL,
  tags        JSONB       NOT NULL DEFAULT '{}'::jsonb
);

SELECT create_hypertable('metrics', 'time', if_not_exists => TRUE);

CREATE INDEX IF NOT EXISTS metrics_metric_time_idx ON metrics (metric, time DESC);
CREATE INDEX IF NOT EXISTS metrics_printer_time_idx ON metrics (printer, time DESC);

-- Event log (state changes, notifications, periodic snapshots)
CREATE TABLE IF NOT EXISTS events (
  time        TIMESTAMPTZ NOT NULL,
  printer     TEXT        NOT NULL,
  job_id      UUID        NULL,
  event_type  TEXT        NOT NULL,
  payload     JSONB       NOT NULL DEFAULT '{}'::jsonb
);

SELECT create_hypertable('events', 'time', if_not_exists => TRUE);

CREATE INDEX IF NOT EXISTS events_type_time_idx ON events (event_type, time DESC);
CREATE INDEX IF NOT EXISTS events_printer_time_idx ON events (printer, time DESC);
