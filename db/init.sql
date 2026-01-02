CREATE EXTENSION IF NOT EXISTS timescaledb;

-- Printer configuration
CREATE TABLE IF NOT EXISTS printers (
  printer_name     TEXT PRIMARY KEY,
  moonraker_host   TEXT NOT NULL,
  moonraker_port   INT  NOT NULL DEFAULT 7125,
  camera_host      TEXT NULL,
  camera_port      INT  NULL DEFAULT 8000,
  enabled          BOOLEAN NOT NULL DEFAULT true,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  metadata         JSONB NOT NULL DEFAULT '{}'::jsonb
);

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

-- Timelapse video tracking
CREATE TABLE IF NOT EXISTS timelapse_videos (
  video_id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id           UUID NOT NULL,
  printer          TEXT NOT NULL,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  filename         TEXT NOT NULL,
  duration_sec     FLOAT NULL,
  frame_count      INT NULL,
  file_size_bytes  BIGINT NULL,
  status           TEXT NOT NULL DEFAULT 'generating',
  error_message    TEXT NULL,
  metadata         JSONB NOT NULL DEFAULT '{}'::jsonb,
  FOREIGN KEY (job_id) REFERENCES jobs(job_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS timelapse_videos_job_idx ON timelapse_videos (job_id);
CREATE INDEX IF NOT EXISTS timelapse_videos_printer_idx ON timelapse_videos (printer, created_at DESC);
