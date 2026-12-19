import re

from fastapi import HTTPException

from catalog_embeddings import MODEL, semantic_vector
from inventory import AVAILABILITY_FILTER, INVENTORY_JOIN


FRAME_COLUMNS = """
    s.sku, s.pku, s.category, s.frame_shape, s.frame_color, s.frame_material,
    s.frame_size, s.frame_construction, s.frame_thickness, s.frame_transparency, s.gender_targeting, s.price_credits,
    '/' || i.path AS image_url, stock.stock_status, stock.availability, stock.restock_on::text AS restock_on
"""
PRIMARY_IMAGE = "LEFT JOIN images i ON i.sku = s.sku AND i.view_code = 0"
FEATURED_SKUS = [1020, 2680, 512, 170, 1350, 2200, 1750]
FILTER_FIELDS = ("frame_color", "frame_thickness", "frame_shape", "frame_transparency", "frame_construction")
FILTER_CLAUSES = "".join(
    f" AND (%({field})s::text IS NULL OR lower(s.{field}) = lower(%({field})s))"
    for field in FILTER_FIELDS
) + """
    AND (%(exclude_frame_shape)s::text IS NULL OR lower(s.frame_shape) <> lower(%(exclude_frame_shape)s))
""" + AVAILABILITY_FILTER


def facet_values(filters):
    return {field: getattr(filters, field) for field in (*FILTER_FIELDS, "exclude_frame_shape", "availability")}


PRICE_SORT = {"price_asc": "price_credits ASC", "price_desc": "price_credits DESC"}
SHAPES = {
    "aviator": ("aviator", "pilot"),
    "browline": ("browline",),
    "butterfly": ("butterfly",),
    "cat eye": ("cat eye",),
    "geometric": ("geometric", "angular", "angular lenses"),
    "oval": ("oval",),
    "rectangle": ("rectangle", "rectangular", "angular"),
    "round": ("round", "circular"),
    "square": ("square", "angular"),
    "wayfarer": ("wayfarer",),
}


def query_attributes(text):
    words = re.findall(r"[a-z0-9]+", text.lower())
    phrase = " " + " ".join(words) + " "

    def positive(term):
        return f" {term} " in phrase and not any(
            f" {negation} {term} " in phrase for negation in ("not", "no", "without", "avoid")
        )

    return {
        "query_terms": phrase,
        "shapes": [shape for shape, synonyms in SHAPES.items() if any(map(positive, synonyms))],
        "thin": any(positive(term) for term in ("thin", "lightweight", "discreet", "wire")),
        "metal": any(positive(term) for term in ("metal", "wire", "wireframe")),
    }


def keyword_results(connection, filters, sku):
    order_by = PRICE_SORT.get(filters.sort, "featured NULLS LAST") + ", sku"
    rows = connection.execute(f"""
        WITH matches AS (
            SELECT {FRAME_COLUMNS}, array_position(%(featured)s::int[], s.sku) AS featured
            FROM skus s {INVENTORY_JOIN} {PRIMARY_IMAGE}
            WHERE (%(category)s = 'all' OR s.category = %(category)s)
              AND s.price_credits <= %(budget)s {FILTER_CLAUSES}
              AND (%(sku)s::int IS NULL OR s.sku = %(sku)s)
              AND NOT EXISTS (
                  SELECT 1 FROM unnest(%(terms)s::text[]) AS term(word)
                  WHERE strpos(lower(concat_ws(' ', s.sku::text, s.category,
                       s.frame_shape, s.frame_color, s.frame_material, s.search_text)), term.word) = 0
              )
        ), products AS (
            SELECT DISTINCT ON (pku) * FROM matches ORDER BY pku, {order_by}
        )
        SELECT * FROM products ORDER BY {order_by}
        LIMIT %(limit)s OFFSET %(offset)s
    """, {
        "featured": FEATURED_SKUS, "category": filters.category, "budget": filters.max_credits or 10_000,
        "sku": sku, "terms": [] if sku is not None else filters.query.lower().split(),
        "limit": filters.limit + 1, "offset": filters.offset, **facet_values(filters),
    }).fetchall()
    for row in rows:
        row.pop("featured")
    return rows


def semantic_results(connection, filters, vector):
    price_order = PRICE_SORT.get(filters.sort)
    order_by = f"{price_order}, relevance DESC, sku" if price_order else "relevance DESC, sku"
    return connection.execute(f"""
        WITH matches AS MATERIALIZED (
            SELECT {FRAME_COLUMNS},
                   1 - (e.embedding <=> %(vector)s::vector) AS cosine,
                   to_tsvector('english', coalesce(s.search_text, ''))
                     @@ plainto_tsquery('english', %(query)s) AS keyword_match,
                   CASE WHEN lower(s.frame_shape) = ANY(%(shapes)s::text[]) THEN 0.12 ELSE 0 END
                     + CASE WHEN %(thin)s AND s.frame_thickness = 'Thin' THEN 0.06 ELSE 0 END
                     + CASE WHEN %(metal)s AND s.frame_material = 'Metal' THEN 0.04 ELSE 0 END
                     + CASE WHEN strpos(%(query_terms)s, ' ' || lower(s.frame_color) || ' ') > 0
                                  AND strpos(%(query_terms)s, ' not ' || lower(s.frame_color) || ' ') = 0
                            THEN 0.05 ELSE 0 END AS attribute_boost
            FROM catalog_embeddings e JOIN skus s USING (sku) {INVENTORY_JOIN} {PRIMARY_IMAGE}
            WHERE e.model = %(model)s
              AND (%(category)s = 'all' OR s.category = %(category)s)
              AND s.price_credits <= %(budget)s {FILTER_CLAUSES}
        ), scored AS (
            SELECT *, cosine + attribute_boost + CASE WHEN keyword_match THEN 0.10 ELSE 0 END AS relevance,
                   max(cosine) OVER () AS best_cosine
            FROM matches
        ), products AS (
            SELECT DISTINCT ON (pku) * FROM scored
            WHERE keyword_match OR cosine >= greatest(0.25, best_cosine - 0.12)
            ORDER BY pku, relevance DESC, sku
        )
        SELECT sku, pku, category, frame_shape, frame_color, frame_material,
               frame_size, frame_construction, frame_thickness, frame_transparency, gender_targeting, price_credits, image_url, stock_status, availability, restock_on
        FROM products ORDER BY {order_by}
        LIMIT %(limit)s OFFSET %(offset)s
    """, {
        "vector": vector, "query": filters.query, "model": MODEL, "category": filters.category,
        "budget": filters.max_credits or 10_000, "limit": filters.limit + 1, "offset": filters.offset,
        **query_attributes(filters.query), **facet_values(filters),
    }).fetchall()


def search_products(connection, filters, _user):
    query = " ".join(filters.query.lower().split())
    sku_text = query.removeprefix("sku ").removeprefix("#")
    is_sku = sku_text.isascii() and sku_text.isdecimal()
    sku = min(int(sku_text), 2_147_483_647) if is_sku else None
    mode = "keyword"
    vector = None
    if query and not is_sku and filters.mode == "semantic":
        available = connection.execute("""
            SELECT EXISTS (SELECT 1 FROM catalog_embeddings WHERE model = %(model)s)
               AND NOT EXISTS (
                   SELECT 1 FROM skus s
                   LEFT JOIN catalog_embeddings e ON e.sku = s.sku AND e.model = %(model)s
                   WHERE nullif(s.search_text, '') IS NOT NULL AND e.sku IS NULL
               ) AS available
        """, {"model": MODEL}).fetchone()["available"]
        if available:
            vector = semantic_vector(query)
    if vector:
        mode = "semantic"
        rows = semantic_results(connection, filters, vector)
    else:
        rows = keyword_results(connection, filters, sku)
    return {
        "items": rows[:filters.limit],
        "next_offset": filters.offset + filters.limit if len(rows) > filters.limit else None,
        "search_mode": mode,
        "availability": filters.availability,
    }


def recommend_similar(connection, args, _user):
    anchor = connection.execute(f"""
        SELECT {FRAME_COLUMNS} FROM skus s {INVENTORY_JOIN} {PRIMARY_IMAGE} WHERE s.sku = %s
    """, (args.sku,)).fetchone()
    if not anchor:
        raise HTTPException(404, "Frame not found.")

    rows = connection.execute(f"""
        WITH anchor AS (
            SELECT s.*, e.embedding FROM skus s
            LEFT JOIN catalog_embeddings e ON e.sku = s.sku AND e.model = %(model)s
            WHERE s.sku = %(sku)s
        ), seeds AS (
            SELECT s.sku, s.sku = a.sku AS is_anchor
            FROM skus s JOIN anchor a USING (pku)
        ), visual AS (
            SELECT target_sku, max(similarity) FILTER (WHERE is_anchor) AS direct,
                   max(similarity) FILTER (WHERE NOT is_anchor) AS from_variant
            FROM (
                SELECT n.similar_sku AS target_sku, n.similarity, seeds.is_anchor
                FROM seeds JOIN frame_neighbors n ON n.sku = seeds.sku
                UNION ALL
                SELECT n.sku AS target_sku, n.similarity, seeds.is_anchor
                FROM seeds JOIN frame_neighbors n ON n.similar_sku = seeds.sku
            ) edges GROUP BY target_sku
        ), signals AS (
            SELECT {FRAME_COLUMNS}, v.direct, v.from_variant,
                   s.pku = a.pku AS same_family,
                   coalesce(s.cluster_id = a.cluster_id, false) AS same_cluster,
                   coalesce(s.frame_shape = a.frame_shape, false) AS same_shape,
                   coalesce(s.frame_material = a.frame_material, false) AS same_material,
                   coalesce(s.frame_construction = a.frame_construction, false) AS same_construction,
                   coalesce(s.frame_color = a.frame_color, false) AS same_color,
                   coalesce(1 - (e.embedding <=> a.embedding), 0) AS description_similarity
            FROM skus s CROSS JOIN anchor a {INVENTORY_JOIN} {PRIMARY_IMAGE}
            LEFT JOIN visual v ON v.target_sku = s.sku
            LEFT JOIN catalog_embeddings e ON e.sku = s.sku AND e.model = %(model)s
            WHERE s.sku <> a.sku AND (%(include_variants)s OR s.pku <> a.pku)
              AND s.category = a.category AND s.price_credits <= %(budget)s {FILTER_CLAUSES}
        ), scored AS (
            SELECT *,
                   greatest(coalesce(direct, 0), coalesce(from_variant, 0) * 0.85) * 0.58
                     + same_family::int * 0.8 + same_cluster::int * 0.08 + same_shape::int * 0.16
                     + same_material::int * 0.04 + same_construction::int * 0.04
                     + same_color::int * 0.02 + description_similarity * 0.08 AS relevance,
                   CASE WHEN same_family THEN 'product_variant'
                        WHEN direct IS NOT NULL THEN 'visual_neighbor'
                        WHEN from_variant IS NOT NULL THEN 'variant_neighbor'
                        WHEN same_cluster THEN 'visual_cluster'
                        WHEN same_shape OR (same_material AND same_construction) THEN 'catalog_attributes'
                        ELSE 'catalog_description'
                   END AS match_source
            FROM signals
            WHERE same_family OR direct IS NOT NULL OR from_variant IS NOT NULL OR same_cluster OR same_shape
               OR (same_material AND same_construction) OR description_similarity >= 0.55
        ), products AS (
            SELECT DISTINCT ON (pku) * FROM scored ORDER BY pku, relevance DESC, sku
        )
        SELECT sku, pku, category, frame_shape, frame_color, frame_material,
               frame_size, frame_construction, frame_thickness, frame_transparency, gender_targeting, price_credits, image_url, stock_status, availability, restock_on, match_source
        FROM products ORDER BY relevance DESC, sku LIMIT %(limit)s
    """, {"sku": args.sku, "budget": args.max_credits or 10_000, "limit": args.limit, "model": MODEL,
            "include_variants": args.include_variants, **facet_values(args)}).fetchall()

    for row in rows:
        row["matched_attributes"] = {
            field: row[f"frame_{field}"] for field in ("shape", "color", "material", "construction", "thickness", "transparency")
            if row[f"frame_{field}"] and row[f"frame_{field}"] == anchor[f"frame_{field}"]
        }
        row["price_difference_credits"] = row["price_credits"] - anchor["price_credits"]
    return {"anchor": anchor, "items": rows}
