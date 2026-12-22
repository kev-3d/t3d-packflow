-- What the order looked like when each report was saved (JSON), so Save & Update can tell the
-- packing team what changed since the previous save. NULL for reports saved before this existed.
ALTER TABLE analysis_reports ADD COLUMN IF NOT EXISTS snapshot_json TEXT;
