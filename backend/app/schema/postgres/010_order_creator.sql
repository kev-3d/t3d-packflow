-- Who created each purchase order (the signed-in user), kept for traceability.
-- created_by is a snapshot of the user's name (or email) at creation time, so it still reads
-- correctly if the user is renamed or removed; created_by_user_id links to the account.
ALTER TABLE orders ADD COLUMN IF NOT EXISTS created_by TEXT NOT NULL DEFAULT '';
ALTER TABLE orders ADD COLUMN IF NOT EXISTS created_by_user_id BIGINT REFERENCES users(id) ON DELETE SET NULL;
