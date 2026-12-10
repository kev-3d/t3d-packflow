-- Product photo stored in the database (WebP, at most 600 px), shown in the catalog.
CREATE TABLE IF NOT EXISTS product_images (
    product_id BIGINT PRIMARY KEY REFERENCES products(id) ON DELETE CASCADE,
    mime_type TEXT NOT NULL,
    content BYTEA NOT NULL,
    updated_at TEXT NOT NULL
);
