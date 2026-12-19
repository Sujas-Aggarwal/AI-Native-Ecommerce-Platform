"""Build a glasses catalog with SKU-linked studio and on-model images."""

import argparse
import csv
import shutil
import sqlite3
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, UnidentifiedImageError


IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}
IMAGE_VIEWS = {
    "0": (0, "open"),
    "1": (1, "isometric"),
    "2": (2, "side"),
    "3": (3, "close"),
    "m0": (10, "male"),
    "w0": (11, "women"),
}
SCHEMA = """
CREATE TABLE skus (
    sku INTEGER PRIMARY KEY,
    pku INTEGER NOT NULL,
    category TEXT NOT NULL
);
CREATE TABLE images (
    sku INTEGER NOT NULL REFERENCES skus(sku),
    view_code INTEGER NOT NULL,
    image_type TEXT NOT NULL,
    path TEXT NOT NULL,
    PRIMARY KEY (sku, view_code)
) WITHOUT ROWID;
"""


def measure_gray(path):
    with Image.open(path) as image:
        image.draft("RGB", (72, 72))
        image = image.convert("RGB")
        image.thumbnail((150, 150))
        rgb = np.asarray(image, dtype=np.int16)

    darkest = rgb.min(axis=-1)
    gray = (darkest >= 227) & ((rgb.max(axis=-1) - darkest) <= 8)
    band = max(1, min(gray.shape) // 20)
    edges = np.concatenate(
        [gray[:band].ravel(), gray[-band:].ravel(),
         gray[band:-band, :band].ravel(), gray[band:-band, -band:].ravel()]
    )
    return float(gray.mean()), float(edges.mean())


def inspect(path):
    source = path.parent.name
    product_id, separator, view = path.stem.rpartition("_")
    if source == "review":
        reason = "review_upload"
        view = ""
    elif source != "product" or not separator or not product_id:
        reason = "unknown_image"
    elif view in {"m0", "w0"}:
        reason = "modeled_product"
    elif view in IMAGE_VIEWS:
        reason = "product_view"
    else:
        reason = "unknown_view"

    try:
        gray_fraction, gray_edge_fraction = measure_gray(path)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as error:
        return product_id, view, "unreadable_image", None, None, str(error)

    detail = ""
    if reason == "product_view" and gray_edge_fraction < 0.90:
        detail = "unexpected_product_background"
    return product_id, view, reason, gray_fraction, gray_edge_fraction, detail


def build_catalog(source, staging):
    paths = sorted(
        path for path in source.glob("*/*/*/*")
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
    )
    counts = Counter()
    family_ids = {}
    sku_ids = {}
    with sqlite3.connect(staging / "catalog.sqlite3") as db:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(SCHEMA)
        with (staging / "image_audit.csv").open("w", newline="", encoding="utf-8") as audit_file:
            audit = csv.writer(audit_file)
            audit.writerow([
                "source_path", "view", "decision", "reason", "gray_fraction",
                "gray_edge_fraction", "detail",
            ])
            with ThreadPoolExecutor(max_workers=8) as workers:
                for path, result in zip(paths, workers.map(inspect, paths)):
                    product_id, view, reason, gray_fraction, gray_edge_fraction, detail = result
                    relative_path = path.relative_to(source)
                    kept = reason in {"product_view", "modeled_product"}
                    counts[reason] += 1
                    audit.writerow([
                        relative_path.as_posix(), view, "keep" if kept else "exclude",
                        reason, gray_fraction, gray_edge_fraction, detail,
                    ])
                    if not kept:
                        continue

                    category, group = relative_path.parts[:2]
                    pku = family_ids.setdefault((category, group), len(family_ids) + 1)
                    sku_key = (pku, product_id)
                    if sku_key not in sku_ids:
                        sku = len(sku_ids) + 1
                        sku_ids[sku_key] = sku
                        db.execute("INSERT INTO skus VALUES (?, ?, ?)", (sku, pku, category))

                    image_path = Path("images") / relative_path
                    view_code, image_type = IMAGE_VIEWS[view]
                    db.execute(
                        "INSERT INTO images VALUES (?, ?, ?, ?)",
                        (sku_ids[sku_key], view_code, image_type, image_path.as_posix()),
                    )
                    target = staging / image_path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, target)

        product_count = db.execute("SELECT COUNT(*) FROM skus").fetchone()[0]
        if not product_count:
            raise ValueError(f"No verified product views found in {source}")
    db.close()
    return product_count, counts


def main():
    data_directory = Path(__file__).resolve().parent.parent / "data"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=data_directory / "glasses")
    parser.add_argument("--output", type=Path, default=data_directory / "glasses_clean")
    args = parser.parse_args()

    source = args.source.resolve()
    output = args.output.resolve()
    if not source.is_dir():
        parser.error(f"Source directory does not exist: {source}")
    if output.exists() or source in output.parents:
        parser.error(f"Output must be a new directory outside the source: {output}")

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".glasses-catalog-", dir=output.parent) as temporary:
        staging = Path(temporary) / "catalog"
        staging.mkdir()
        product_count, counts = build_catalog(source, staging)
        staging.rename(output)

    print(f"Built catalog for {product_count:,} products at {output}")
    for reason, count in sorted(counts.items()):
        print(f"  {reason}: {count:,}")


if __name__ == "__main__":
    main()
