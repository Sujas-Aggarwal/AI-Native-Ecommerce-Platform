CREATE TABLE IF NOT EXISTS oauth_flows (
    state_hash text PRIMARY KEY,
    nonce text NOT NULL,
    verifier text NOT NULL,
    expires_at timestamptz NOT NULL
);

ALTER TABLE oauth_flows ADD COLUMN IF NOT EXISTS return_to text NOT NULL DEFAULT '/account';
ALTER TABLE oauth_flows ADD COLUMN IF NOT EXISTS mcp_authorization jsonb;

CREATE TABLE IF NOT EXISTS shop_credentials (
    token_hash text PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('session', 'mcp')),
    expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS shop_credentials_user_kind_idx ON shop_credentials (user_id, kind);
ALTER TABLE shop_credentials ADD COLUMN IF NOT EXISTS mcp_resource text;

CREATE TABLE IF NOT EXISTS mcp_oauth_clients (
    id text PRIMARY KEY,
    redirect_uris text[] NOT NULL
);

CREATE TABLE IF NOT EXISTS mcp_oauth_codes (
    code_hash text PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    client_id text NOT NULL REFERENCES mcp_oauth_clients (id),
    redirect_uri text NOT NULL,
    challenge text NOT NULL,
    resource text NOT NULL,
    expires_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS cart_items (
    user_id bigint NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    sku integer NOT NULL REFERENCES skus (sku),
    quantity integer NOT NULL CHECK (quantity BETWEEN 1 AND 10),
    PRIMARY KEY (user_id, sku)
);

CREATE TABLE IF NOT EXISTS shop_orders (
    id uuid PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users (id),
    request_id uuid NOT NULL,
    cart_revision text NOT NULL,
    total_credits bigint NOT NULL CHECK (total_credits > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, request_id)
);

CREATE TABLE IF NOT EXISTS shop_order_items (
    order_id uuid NOT NULL REFERENCES shop_orders (id),
    sku integer NOT NULL REFERENCES skus (sku),
    quantity integer NOT NULL CHECK (quantity BETWEEN 1 AND 10),
    unit_price_credits integer NOT NULL CHECK (unit_price_credits > 0),
    PRIMARY KEY (order_id, sku)
);

CREATE TABLE IF NOT EXISTS profile_photos (
    user_id bigint PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    photo bytea NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS product_views (
    user_id bigint NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    sku integer NOT NULL REFERENCES skus (sku) ON DELETE CASCADE,
    viewed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, sku)
);
CREATE INDEX IF NOT EXISTS product_views_recent_idx ON product_views (user_id, viewed_at DESC);

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS catalog_embeddings (
    sku integer PRIMARY KEY REFERENCES skus (sku) ON DELETE CASCADE,
    model text NOT NULL,
    content_hash text NOT NULL,
    embedding vector(512) NOT NULL
);

CREATE INDEX IF NOT EXISTS frame_neighbors_similar_sku_idx ON frame_neighbors (similar_sku);

CREATE TABLE IF NOT EXISTS saved_addresses (
    id uuid PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    details jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS saved_addresses_user_idx ON saved_addresses(user_id);

CREATE TABLE IF NOT EXISTS prescription_profiles (
    id uuid PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    details jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS prescription_profiles_user_idx ON prescription_profiles(user_id);

ALTER TABLE shop_orders
    ADD COLUMN IF NOT EXISTS shipping_address jsonb,
    ADD COLUMN IF NOT EXISTS delivery_earliest date,
    ADD COLUMN IF NOT EXISTS delivery_latest date,
    ADD COLUMN IF NOT EXISTS checkout_hash text;

CREATE TABLE IF NOT EXISTS shop_order_lenses (
    order_id uuid NOT NULL,
    sku integer NOT NULL,
    pair_number integer NOT NULL CHECK (pair_number BETWEEN 1 AND 10),
    lens_code text NOT NULL,
    lens_name text NOT NULL,
    lens_credits integer NOT NULL CHECK (lens_credits >= 0),
    prescription jsonb,
    PRIMARY KEY (order_id, sku, pair_number),
    FOREIGN KEY (order_id, sku) REFERENCES shop_order_items(order_id, sku)
);

CREATE TABLE IF NOT EXISTS sku_inventory (
    sku integer PRIMARY KEY REFERENCES skus(sku),
    stock_quantity integer NOT NULL DEFAULT 0 CHECK (stock_quantity BETWEEN 0 AND 1000000),
    restock_on date
);

CREATE TABLE IF NOT EXISTS inventory_transactions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sku integer NOT NULL REFERENCES sku_inventory(sku),
    quantity_delta integer NOT NULL CHECK (quantity_delta <> 0),
    reason text NOT NULL CHECK (btrim(reason) <> ''),
    order_id uuid,
    actor_user_id bigint REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (order_id, sku) REFERENCES shop_order_items(order_id, sku),
    UNIQUE (order_id, sku),
    CHECK (order_id IS NULL OR quantity_delta < 0)
);
CREATE INDEX IF NOT EXISTS inventory_transactions_sku_idx ON inventory_transactions(sku, id DESC);

CREATE OR REPLACE FUNCTION apply_inventory_transaction() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE sku_inventory SET stock_quantity = stock_quantity + NEW.quantity_delta WHERE sku = NEW.sku;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION prevent_inventory_transaction_changes() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Inventory transactions are append-only';
END;
$$;

CREATE OR REPLACE TRIGGER apply_inventory_transaction
AFTER INSERT ON inventory_transactions
FOR EACH ROW EXECUTE FUNCTION apply_inventory_transaction();

CREATE OR REPLACE TRIGGER prevent_inventory_transaction_changes
BEFORE UPDATE OR DELETE ON inventory_transactions
FOR EACH ROW EXECUTE FUNCTION prevent_inventory_transaction_changes();

CREATE OR REPLACE VIEW storefront_inventory AS
SELECT sku, stock_quantity,
       CASE
           WHEN stock_quantity > 0 THEN 'in_stock'
           WHEN restock_on >= (now() AT TIME ZONE 'Asia/Kolkata')::date THEN 'restocking'
           ELSE 'out_of_stock'
       END AS availability,
       CASE WHEN restock_on >= (now() AT TIME ZONE 'Asia/Kolkata')::date THEN restock_on END AS restock_on,
       CASE
           WHEN stock_quantity = 0 THEN 'out_of_stock'
           WHEN stock_quantity < 10 THEN 'limited_stock'
           ELSE 'in_stock'
       END AS stock_status
FROM sku_inventory;

CREATE TABLE IF NOT EXISTS shopping_actions (
    id uuid PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('address', 'prescription', 'checkout')),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'completed', 'cancelled')),
    draft jsonb,
    draft_key text NOT NULL,
    result jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT now() + interval '30 minutes'
);
CREATE INDEX IF NOT EXISTS shopping_actions_expiry_idx ON shopping_actions(expires_at);
CREATE INDEX IF NOT EXISTS shopping_actions_owner_idx ON shopping_actions(user_id, created_at DESC);

WITH active_addresses AS (
    SELECT id, row_number() OVER (PARTITION BY user_id ORDER BY created_at DESC, id DESC) AS position
    FROM shopping_actions
    WHERE kind = 'address' AND status = 'pending' AND expires_at > now()
)
UPDATE shopping_actions
SET status = 'cancelled', draft = NULL, draft_key = ''
WHERE kind = 'address' AND status = 'pending'
  AND (expires_at <= now() OR id IN (SELECT id FROM active_addresses WHERE position > 1));

CREATE UNIQUE INDEX IF NOT EXISTS shopping_actions_one_pending_address_idx
    ON shopping_actions(user_id) WHERE kind = 'address' AND status = 'pending';

WITH active_prescriptions AS (
    SELECT id, row_number() OVER (PARTITION BY user_id ORDER BY created_at DESC, id DESC) AS position
    FROM shopping_actions
    WHERE kind = 'prescription' AND status = 'pending' AND expires_at > now()
)
UPDATE shopping_actions
SET status = 'cancelled', draft = NULL, draft_key = ''
WHERE kind = 'prescription' AND status = 'pending'
  AND (expires_at <= now() OR id IN (SELECT id FROM active_prescriptions WHERE position > 1));

CREATE UNIQUE INDEX IF NOT EXISTS shopping_actions_one_pending_prescription_idx
    ON shopping_actions(user_id) WHERE kind = 'prescription' AND status = 'pending';

ALTER TABLE profile_photos
    ADD COLUMN IF NOT EXISTS tryon_portrait bytea,
    ADD COLUMN IF NOT EXISTS tryon_geometry jsonb;


-- One current payment review for the live bag. The epoch fences off work started before cancellation.
ALTER TABLE users ADD COLUMN IF NOT EXISTS checkout_epoch uuid NOT NULL DEFAULT gen_random_uuid();
ALTER TABLE users ADD COLUMN IF NOT EXISTS assistant_mode text
    CHECK (assistant_mode IN ('full', 'compact', 'voice'));

CREATE TABLE IF NOT EXISTS checkout_reviews (
    user_id bigint PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    id uuid NOT NULL UNIQUE,
    cart_revision text NOT NULL,
    configuration jsonb NOT NULL,
    snapshot_hash text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT now() + interval '30 minutes'
);

UPDATE shopping_actions
SET status = 'cancelled', draft = NULL, draft_key = ''
WHERE kind = 'checkout' AND status = 'pending';
