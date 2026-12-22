-- Catalog list prices for reference (order lines still take their price from the PO).
-- NULL = no price set. USD and EUR are stored separately, without conversion.
ALTER TABLE products ADD COLUMN IF NOT EXISTS price_usd DOUBLE PRECISION CHECK (price_usd >= 0);
ALTER TABLE products ADD COLUMN IF NOT EXISTS price_eur DOUBLE PRECISION CHECK (price_eur >= 0);
ALTER TABLE products ADD COLUMN IF NOT EXISTS reseller_price_usd DOUBLE PRECISION CHECK (reseller_price_usd >= 0);
ALTER TABLE products ADD COLUMN IF NOT EXISTS reseller_price_eur DOUBLE PRECISION CHECK (reseller_price_eur >= 0);
