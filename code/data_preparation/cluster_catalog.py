"""Group similar frame builds using only the catalog's open images.

Uses grayscale SigLIP features and aligned edge descriptors. Requires the
tag_catalog.py dependencies plus scikit-learn.
"""

import argparse
import sqlite3
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageOps
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import normalize
from transformers import AutoModel, AutoProcessor

from enrich_catalog import BUILD_FIELDS, refresh_skus
from tag_catalog import FRONT_IMAGES, MODEL, MODEL_REVISION, load_references, prepare_crops, unit


NEIGHBOR_COUNT = 8


def describe_edges(crop):
    # The crop already preserves aspect ratio and centers the visible frame.
    image = np.asarray(crop.resize((128, 128), Image.Resampling.LANCZOS), dtype=np.float32)
    dy, dx = np.gradient(image)
    magnitude = np.hypot(dx, dy)
    orientation = (np.arctan2(dy, dx) % np.pi) * (8 / np.pi)
    base = np.floor(orientation).astype(int)
    fraction = orientation - base
    histogram = np.stack([
        (
            magnitude * ((base % 8 == index) * (1 - fraction) + ((base + 1) % 8 == index) * fraction)
        ).reshape(8, 16, 8, 16).sum(axis=(1, 3))
        for index in range(8)
    ], axis=-1)
    # Limit the influence of a single strong edge or lens tint.
    histogram /= np.maximum(histogram.sum(axis=-1, keepdims=True), 140)
    return np.sqrt(histogram).ravel()


def load_photo(path):
    crop = ImageOps.grayscale(prepare_crops(path)[0])
    return crop.convert("RGB"), describe_edges(crop)


@torch.inference_mode()
def extract_features(rows, root, batch_size):
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    dtype = torch.float16 if device == "mps" else torch.float32
    processor = AutoProcessor.from_pretrained(MODEL, revision=MODEL_REVISION, use_fast=False)
    model = AutoModel.from_pretrained(MODEL, revision=MODEL_REVISION, torch_dtype=dtype).eval().to(device)
    semantics = []
    outlines = []
    with ThreadPoolExecutor(max_workers=4) as workers:
        for start in range(0, len(rows), batch_size):
            paths = [root / path for _, path, _ in rows[start:start + batch_size]]
            crops, edges = zip(*workers.map(load_photo, paths))
            tensors = processor(images=crops, return_tensors="pt")
            tensors = {key: value.to(device=device, dtype=dtype) for key, value in tensors.items()}
            semantics.append(unit(model.get_image_features(**tensors)).cpu().numpy())
            outlines.extend(edges)
            if start == 0 or ((start // batch_size + 1) % 10 == 0) or start + batch_size >= len(rows):
                print(f"Encoded {start + len(crops):,} / {len(rows):,} frames", file=sys.stderr, flush=True)
    return np.concatenate(semantics), normalize(np.stack(outlines))


def combine_features(semantics, outlines, edge_weight):
    return np.concatenate(
        (semantics * np.sqrt(1 - edge_weight), outlines * np.sqrt(edge_weight)), axis=1
    ).astype(np.float32)


def ordered_neighbors(features, rows):
    neighbors = {}
    for category in sorted({category for _, _, category in rows}):
        positions = np.array([index for index, row in enumerate(rows) if row[2] == category])
        similarities = np.clip(features[positions] @ features[positions].T, -1, 1)
        np.fill_diagonal(similarities, -np.inf)
        count = min(NEIGHBOR_COUNT, len(positions) - 1)
        for index, position in enumerate(positions):
            closest = np.argsort(-similarities[index], kind="stable")[:count]
            neighbors[position] = [(int(positions[i]), float(similarities[index, i])) for i in closest]
    return neighbors


def evaluate_neighbors(neighbors, rows, families, references):
    hits = total = 0
    family_sizes = Counter(families.values())
    agreements = Counter()
    reviewed = Counter()
    for position, nearby in neighbors.items():
        sku, path, _ = rows[position]
        family = families[sku]
        if family_sizes[family] > 1:
            total += 1
            hits += any(families[rows[other][0]] == family for other, _ in nearby[:5])
        if path not in references:
            continue
        for attribute in BUILD_FIELDS:
            label = references[path].get(attribute)
            if not label:
                continue
            for other, _ in nearby:
                other_label = references.get(rows[other][1], {}).get(attribute)
                if other_label:
                    reviewed[attribute] += 1
                    agreements[attribute] += label == other_label
                    break
    return (hits, total), dict(agreements), dict(reviewed)


def form_clusters(features, rows):
    clusters = []
    for category in sorted({category for _, _, category in rows}):
        positions = np.array([index for index, row in enumerate(rows) if row[2] == category])
        vectors = features[positions]
        if len(vectors) < 18:
            clusters.append(positions)
            continue

        best_score = -np.inf
        best_labels = None
        for average_size in (24, 36, 54):
            count = max(2, round(len(vectors) / average_size))
            labels = KMeans(n_clusters=count, n_init=5, random_state=42).fit_predict(vectors)
            score = silhouette_score(vectors, labels, metric="cosine")
            if score > best_score:
                best_score, best_labels = score, labels
            print(f"{category}: {count} clusters, cosine silhouette {score:.3f}", file=sys.stderr)
        print(f"{category}: chose {len(set(best_labels))} clusters", file=sys.stderr)
        for label in sorted(set(best_labels)):
            clusters.append(positions[best_labels == label])

    groups = []
    for positions in clusters:
        vectors = features[positions]
        representative = positions[np.argmax(vectors @ vectors.mean(axis=0))]
        similarities = np.clip(vectors @ features[representative], -1, 1)
        groups.append((int(representative), positions, similarities))
    return sorted(groups, key=lambda group: rows[group[0]][0])


def read_catalog(path):
    with closing(sqlite3.connect(path)) as db:
        rows = db.execute(FRONT_IMAGES).fetchall()
        families = dict(db.execute("SELECT sku, pku FROM skus"))
    if not rows or len(rows) != len(families):
        raise ValueError("Expected exactly one open image per SKU")
    return rows, families


def publish(path, rows, families, groups, neighbors):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE")
        if db.execute(FRONT_IMAGES).fetchall() != rows or dict(db.execute("SELECT sku, pku FROM skus")) != families:
            raise RuntimeError("The catalog changed during clustering. Run clustering again.")
        db.execute("""
            CREATE TABLE IF NOT EXISTS frame_clusters (
                sku INTEGER PRIMARY KEY REFERENCES skus(sku),
                cluster_id INTEGER NOT NULL,
                representative_sku INTEGER NOT NULL REFERENCES skus(sku),
                similarity REAL NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS frame_neighbors (
                sku INTEGER NOT NULL REFERENCES skus(sku),
                neighbor_rank INTEGER NOT NULL,
                similar_sku INTEGER NOT NULL REFERENCES skus(sku),
                similarity REAL NOT NULL,
                PRIMARY KEY (sku, neighbor_rank)
            ) WITHOUT ROWID
        """)
        db.execute("DELETE FROM frame_clusters")
        db.execute("DELETE FROM frame_neighbors")
        db.executemany("INSERT INTO frame_clusters VALUES (?, ?, ?, ?)", (
            (rows[position][0], cluster_id, rows[representative][0], float(similarity))
            for cluster_id, (representative, members, similarities) in enumerate(groups, 1)
            for position, similarity in zip(members, similarities)
        ))
        db.executemany("INSERT INTO frame_neighbors VALUES (?, ?, ?, ?)", (
            (rows[position][0], rank, rows[other][0], similarity)
            for position, nearby in neighbors.items()
            for rank, (other, similarity) in enumerate(nearby, 1)
        ))
        refresh_skus(db)


def cluster_and_publish(path, rows, families, semantics, outlines):
    references = load_references()
    best = None
    for edge_weight in (0.0, 0.15, 0.35):
        features = combine_features(semantics, outlines, edge_weight)
        neighbors = ordered_neighbors(features, rows)
        (hits, total), agreements, reviewed = evaluate_neighbors(neighbors, rows, families, references)
        print(
            f"Edge weight {edge_weight:g}: family hit@5 {hits}/{total}, "
            f"reviewed tag matches {agreements} out of {reviewed}",
            file=sys.stderr,
        )
        # Source families are a proxy for design similarity. Use the outcomes
        # on families to compare representations while keeping label review separate.
        if best is None or hits > best[0]:
            best = (hits, features, neighbors, edge_weight)

    _, features, neighbors, edge_weight = best
    groups = form_clusters(features, rows)
    publish(path, rows, families, groups, neighbors)
    print(f"Clustered {len(rows):,} SKUs into {len(groups)} groups (edge weight {edge_weight:g}).")


def main():
    default = Path(__file__).resolve().parent.parent / "data" / "glasses_clean" / "catalog.sqlite3"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=default)
    parser.add_argument("--batch-size", type=int, default=48)
    args = parser.parse_args()
    if args.batch_size < 1:
        parser.error("batch size must be positive")
    if not args.catalog.is_file():
        parser.error(f"catalog does not exist: {args.catalog}")
    rows, families = read_catalog(args.catalog)
    semantic, outline = extract_features(rows, args.catalog.parent, args.batch_size)
    cluster_and_publish(args.catalog, rows, families, semantic, outline)


if __name__ == "__main__":
    main()
