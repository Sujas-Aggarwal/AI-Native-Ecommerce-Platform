"""Combine existing image tags and build clusters into SKU records."""

import argparse
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path


TAG_FIELDS = (
    "frame_shape", "frame_thickness", "frame_color", "color_pattern",
    "frame_finish", "frame_transparency", "frame_texture", "frame_construction",
    "frame_size", "bridge_type", "temple_style", "temple_thickness",
    "nose_pad_type", "frame_material", "gender_targeting",
)
BUILD_FIELDS = ("frame_shape", "frame_thickness", "frame_construction")
INFERRED_FIELDS = ("frame_shape", "frame_thickness")
ENRICHMENT_COLUMNS = {
    "cluster_id": "INTEGER",
    **dict.fromkeys(TAG_FIELDS, "TEXT"),
    "search_text": "TEXT",
    "inferred_tags": "TEXT",
}
REQUIRED_TABLES = {"frame_tags", "frame_clusters", "frame_neighbors"}


def infer_missing_build_tags(sku, tags, evidence, cluster, neighbors, cluster_counts, cluster_size):
    inferred = {}
    for field in INFERRED_FIELDS:
        if tags[field] is not None:
            continue
        if field == "frame_thickness" and tags["frame_construction"] == "Rimless":
            continue

        known = [(neighbor, similarity, label[field]) for neighbor, similarity, label in neighbors.get(sku, ())
                 if similarity >= 0.90 and label[field] is not None]
        votes = Counter(label for _, _, label in known)
        if not votes:
            continue
        label, vote_count = votes.most_common(1)[0]
        if vote_count < 4 or vote_count / len(known) < 0.80:
            continue
        supporting = [(neighbor, similarity) for neighbor, similarity, candidate in known if candidate == label]
        if max(similarity for _, similarity in supporting) < 0.925:
            continue
        if evidence.get(field, {}).get("candidate") != label:
            continue

        counts = cluster_counts[cluster, field]
        total = sum(counts.values())
        if counts[label] < 8 or counts[label] / total < 0.75 or total / cluster_size < 0.60:
            continue

        inferred[field] = {
            "label": label,
            "neighbor_skus": [neighbor for neighbor, _ in supporting],
            "neighbor_votes": len(known),
            "top_similarity": round(max(similarity for _, similarity in supporting), 4),
            "cluster_support": counts[label],
            "cluster_tagged": total,
        }
    return inferred


def search_text(sku, pku, category, tags):
    details = [f"SKU {sku}", f"product family {pku}", category]
    details.extend(
        f"{field.replace('_', ' ')} {tags[field]}"
        for field in TAG_FIELDS if tags[field] is not None
    )
    return ". ".join(details) + "."


def ensure_cluster_profiles(db):
    tagged_rows = " UNION ALL ".join(
        f"SELECT sku, '{attribute}' AS attribute, {attribute} AS label "
        f"FROM frame_tags WHERE {attribute} IS NOT NULL"
        for attribute in BUILD_FIELDS
    )
    db.execute(f"""
        CREATE VIEW IF NOT EXISTS frame_cluster_profiles AS
        WITH tags AS ({tagged_rows}),
        counts AS (
            SELECT cluster_id, attribute, label, COUNT(*) AS label_count
            FROM frame_clusters JOIN tags USING (sku)
            GROUP BY cluster_id, attribute, label
        ),
        sizes AS (SELECT cluster_id, COUNT(*) AS cluster_size FROM frame_clusters GROUP BY cluster_id)
        SELECT counts.cluster_id, attribute, label, label_count, cluster_size,
               SUM(label_count) OVER (PARTITION BY counts.cluster_id, attribute) AS tagged_members
        FROM counts JOIN sizes USING (cluster_id)
    """)


def refresh_skus(db):
    """Update SKU records inside the caller's transaction when inputs are ready."""
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if not REQUIRED_TABLES.issubset(tables):
        return None
    ensure_cluster_profiles(db)

    source_tags = {}
    evidence_by_sku = {}
    for sku, evidence, *values in db.execute(f"SELECT sku, evidence, {', '.join(TAG_FIELDS)} FROM frame_tags"):
        source_tags[sku] = dict(zip(TAG_FIELDS, values))
        evidence_by_sku[sku] = json.loads(evidence)
    clusters = dict(db.execute("SELECT sku, cluster_id FROM frame_clusters"))
    skus = db.execute("SELECT sku, pku, category FROM skus ORDER BY sku").fetchall()
    sku_ids = {sku for sku, _, _ in skus}
    if not sku_ids or set(source_tags) != sku_ids or set(clusters) != sku_ids:
        raise ValueError("Each SKU must have an open-image tag record and a cluster")

    cluster_sizes = Counter(clusters.values())
    cluster_counts = defaultdict(Counter)
    neighbors = defaultdict(list)
    for sku, tags in source_tags.items():
        for field in INFERRED_FIELDS:
            if tags[field] is not None:
                cluster_counts[clusters[sku], field][tags[field]] += 1
    for sku, other, similarity in db.execute("""
        SELECT sku, similar_sku, similarity FROM frame_neighbors ORDER BY sku, neighbor_rank
    """):
        neighbors[sku].append((other, similarity, source_tags[other]))

    existing_columns = {row[1] for row in db.execute("PRAGMA table_info(skus)")}
    for column, type_name in ENRICHMENT_COLUMNS.items():
        if column not in existing_columns:
            db.execute(f"ALTER TABLE skus ADD COLUMN {column} {type_name}")

    inferred_counts = Counter()
    updates = []
    for sku, pku, category in skus:
        cluster = clusters[sku]
        tags = source_tags[sku].copy()
        inferred = infer_missing_build_tags(
            sku, tags, evidence_by_sku[sku], cluster, neighbors, cluster_counts, cluster_sizes[cluster]
        )
        for field, info in inferred.items():
            tags[field] = info["label"]
        inferred_counts.update(inferred.keys())
        updates.append((
            cluster, *(tags[field] for field in TAG_FIELDS),
            search_text(sku, pku, category, tags),
            json.dumps(inferred, separators=(",", ":")) if inferred else None, sku,
        ))
    assignments = ", ".join(f"{field} = ?" for field in ENRICHMENT_COLUMNS)
    db.executemany(f"UPDATE skus SET {assignments} WHERE sku = ?", updates)
    return len(updates), dict(inferred_counts)


def main():
    default = Path(__file__).resolve().parent.parent / "data" / "glasses_clean" / "catalog.sqlite3"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=default)
    args = parser.parse_args()
    if not args.catalog.is_file():
        parser.error(f"catalog does not exist: {args.catalog}")
    with closing(sqlite3.connect(args.catalog)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE")
        result = refresh_skus(db)
        if result is None:
            parser.error("run tag_catalog.py and cluster_catalog.py first")
    count, inferred = result
    print(json.dumps({"enriched_skus": count, "inferred_tags": inferred}))


if __name__ == "__main__":
    main()
