CREATE TABLE products (
    pku integer PRIMARY KEY,
    base_price_credits integer NOT NULL CHECK (base_price_credits BETWEEN 1000 AND 10000)
);

CREATE TABLE skus (
    sku integer PRIMARY KEY,
    pku integer NOT NULL REFERENCES products (pku),
    category text NOT NULL,
    cluster_id integer,
    frame_shape text,
    frame_thickness text,
    frame_color text,
    color_pattern text,
    frame_finish text,
    frame_transparency text,
    frame_texture text,
    frame_construction text,
    frame_size text,
    bridge_type text,
    temple_style text,
    temple_thickness text,
    nose_pad_type text,
    frame_material text,
    gender_targeting text,
    search_text text,
    inferred_tags jsonb,
    price_credits integer NOT NULL CHECK (price_credits BETWEEN 1000 AND 10000)
);

CREATE INDEX skus_pku_idx ON skus (pku);
CREATE INDEX skus_category_idx ON skus (category);

CREATE TABLE images (
    sku integer NOT NULL REFERENCES skus (sku),
    view_code integer NOT NULL,
    image_type text NOT NULL,
    path text NOT NULL,
    PRIMARY KEY (sku, view_code)
);

CREATE TABLE frame_tags (
    sku integer PRIMARY KEY,
    view_code integer NOT NULL CHECK (view_code = 0),
    frame_shape text,
    frame_thickness text,
    frame_color text,
    color_pattern text,
    frame_finish text,
    frame_transparency text,
    frame_texture text,
    frame_construction text,
    bridge_type text,
    nose_pad_type text,
    frame_material text,
    frame_size text,
    temple_style text,
    temple_thickness text,
    gender_targeting text,
    model text NOT NULL,
    evidence jsonb NOT NULL,
    FOREIGN KEY (sku, view_code) REFERENCES images (sku, view_code)
);

CREATE TABLE frame_clusters (
    sku integer PRIMARY KEY REFERENCES skus (sku),
    cluster_id integer NOT NULL,
    representative_sku integer NOT NULL REFERENCES skus (sku),
    similarity double precision NOT NULL
);

CREATE INDEX frame_clusters_cluster_id_idx ON frame_clusters (cluster_id);

CREATE TABLE frame_neighbors (
    sku integer NOT NULL REFERENCES skus (sku),
    neighbor_rank integer NOT NULL,
    similar_sku integer NOT NULL REFERENCES skus (sku),
    similarity double precision NOT NULL,
    PRIMARY KEY (sku, neighbor_rank)
);

CREATE VIEW frame_cluster_profiles AS
WITH tags AS (
    SELECT sku, 'frame_shape' AS attribute, frame_shape AS label
    FROM frame_tags WHERE frame_shape IS NOT NULL
    UNION ALL
    SELECT sku, 'frame_thickness', frame_thickness
    FROM frame_tags WHERE frame_thickness IS NOT NULL
    UNION ALL
    SELECT sku, 'frame_construction', frame_construction
    FROM frame_tags WHERE frame_construction IS NOT NULL
),
counts AS (
    SELECT cluster_id, attribute, label, COUNT(*) AS label_count
    FROM frame_clusters JOIN tags USING (sku)
    GROUP BY cluster_id, attribute, label
),
sizes AS (
    SELECT cluster_id, COUNT(*) AS cluster_size
    FROM frame_clusters
    GROUP BY cluster_id
)
SELECT counts.cluster_id, attribute, label, label_count, cluster_size,
       SUM(label_count) OVER (PARTITION BY counts.cluster_id, attribute) AS tagged_members
FROM counts JOIN sizes USING (cluster_id);

CREATE TABLE users (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email text NOT NULL CHECK (email <> '' AND email = btrim(email)),
    display_name text NOT NULL CHECK (btrim(display_name) <> ''),
    role text NOT NULL DEFAULT 'customer' CHECK (role IN ('customer', 'owner')),
    is_demo boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX users_email_idx ON users (lower(email));

CREATE TABLE google_identities (
    google_sub text PRIMARY KEY CHECK (btrim(google_sub) <> ''),
    user_id bigint NOT NULL UNIQUE REFERENCES users (id),
    linked_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE credit_wallets (
    user_id bigint PRIMARY KEY REFERENCES users (id),
    balance_credits bigint NOT NULL DEFAULT 0 CHECK (balance_credits >= 0)
);

CREATE TABLE credit_transactions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES credit_wallets (user_id),
    amount_credits bigint NOT NULL CHECK (amount_credits <> 0),
    reference text NOT NULL CHECK (btrim(reference) <> ''),
    description text NOT NULL CHECK (btrim(description) <> ''),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, reference)
);

CREATE FUNCTION apply_credit_transaction() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE credit_wallets SET balance_credits = balance_credits + NEW.amount_credits
    WHERE user_id = NEW.user_id;
    RETURN NEW;
END;
$$;

CREATE TRIGGER apply_credit_transaction
AFTER INSERT ON credit_transactions
FOR EACH ROW EXECUTE FUNCTION apply_credit_transaction();

CREATE FUNCTION prevent_credit_transaction_changes() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Credit transactions are append-only';
END;
$$;

CREATE TRIGGER prevent_credit_transaction_changes
BEFORE UPDATE OR DELETE ON credit_transactions
FOR EACH ROW EXECUTE FUNCTION prevent_credit_transaction_changes();
