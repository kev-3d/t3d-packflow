-- Packing priority of each purchase order: low, medium (default) or high.
-- Only admins change it; priority_set_by is a snapshot of their name (or email) and
-- priority_set_at when they changed it, so a wrong priority can be traced and corrected.
ALTER TABLE orders ADD COLUMN IF NOT EXISTS priority TEXT NOT NULL DEFAULT 'medium';
ALTER TABLE orders ADD COLUMN IF NOT EXISTS priority_set_by TEXT NOT NULL DEFAULT '';
ALTER TABLE orders ADD COLUMN IF NOT EXISTS priority_set_at TEXT;
