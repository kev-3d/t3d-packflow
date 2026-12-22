-- One Slack thread per order: the first message ("ready to pack") opens it, later events reply in it.
CREATE TABLE IF NOT EXISTS slack_threads (
    order_id BIGINT PRIMARY KEY REFERENCES orders(id) ON DELETE CASCADE,
    channel TEXT NOT NULL,
    ts TEXT NOT NULL,
    root_json TEXT NOT NULL,
    status_title TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
ALTER TABLE slack_outbox ADD COLUMN IF NOT EXISTS order_id BIGINT;
ALTER TABLE slack_outbox ADD COLUMN IF NOT EXISTS thread_role TEXT;
ALTER TABLE slack_outbox ADD COLUMN IF NOT EXISTS root_status TEXT;
ALTER TABLE slack_outbox ADD COLUMN IF NOT EXISTS root_json TEXT;
ALTER TABLE slack_outbox ADD COLUMN IF NOT EXISTS slack_ts TEXT;
ALTER TABLE slack_outbox ADD COLUMN IF NOT EXISTS via TEXT;
CREATE INDEX IF NOT EXISTS idx_slack_outbox_order ON slack_outbox (order_id, thread_role, status);
