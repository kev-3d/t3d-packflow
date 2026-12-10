-- Editable packing list: one draft per order. The plan's boxes are the starting point; the
-- warehouse adjusts boxes, allocations and measured weights. finalized_at is set only when the
-- draft had no blocking issues; any later save clears it. revision guards concurrent edits.
CREATE TABLE IF NOT EXISTS packing_lists (
    order_id BIGINT PRIMARY KEY REFERENCES orders(id) ON DELETE CASCADE,
    draft_json TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    finalized_at TEXT,
    updated_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
