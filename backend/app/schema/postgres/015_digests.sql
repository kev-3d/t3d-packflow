-- Daily / weekly / monthly Slack digests.
-- packed_at: when the package was marked packed (NULL while to_pack). Packages packed before this column
-- existed get their last update time, an approximation good enough for the first digests.
ALTER TABLE shipments ADD COLUMN IF NOT EXISTS packed_at TEXT;
UPDATE shipments SET packed_at = updated_at WHERE packed_at IS NULL AND pack_status IN ('packed', 'picked_up');
CREATE INDEX IF NOT EXISTS shipments_packed_at_idx ON shipments (packed_at);
CREATE INDEX IF NOT EXISTS shipments_picked_up_at_idx ON shipments (picked_up_at);

-- One row per digest sent (kind + first day of its period), so a restart or a second worker never sends it twice.
CREATE TABLE IF NOT EXISTS digest_runs (
    kind TEXT NOT NULL CHECK (kind IN ('daily', 'weekly', 'monthly')),
    period_start TEXT NOT NULL,
    outbox_status TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (kind, period_start)
);
