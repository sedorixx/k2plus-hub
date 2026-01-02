-- TimescaleDB Retention & Compression Policies
-- Run this script manually after initial setup to enable automatic data management

-- Enable compression on metrics hypertable (compress data older than 7 days)
ALTER TABLE metrics SET (
  timescaledb.compress,
  timescaledb.compress_segmentby = 'printer,metric',
  timescaledb.compress_orderby = 'time DESC'
);

-- Add compression policy: compress chunks older than 7 days
SELECT add_compression_policy('metrics', INTERVAL '7 days');

-- Add retention policy: drop raw data older than 90 days
-- (compressed data will be kept longer automatically)
SELECT add_retention_policy('metrics', INTERVAL '90 days');

-- Enable compression on events hypertable
ALTER TABLE events SET (
  timescaledb.compress,
  timescaledb.compress_segmentby = 'printer,event_type',
  timescaledb.compress_orderby = 'time DESC'
);

-- Add compression policy for events: compress chunks older than 7 days
SELECT add_compression_policy('events', INTERVAL '7 days');

-- Add retention policy for events: drop data older than 90 days
SELECT add_retention_policy('events', INTERVAL '90 days');

-- View compression stats
-- Run this query to see compression effectiveness:
-- SELECT * FROM timescaledb_information.compression_settings;
-- SELECT * FROM timescaledb_information.chunks WHERE is_compressed = true;

-- Manual compression (if needed):
-- SELECT compress_chunk(i) FROM show_chunks('metrics', older_than => INTERVAL '7 days') i;
-- SELECT compress_chunk(i) FROM show_chunks('events', older_than => INTERVAL '7 days') i;
