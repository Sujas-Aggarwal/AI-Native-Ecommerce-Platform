"""Generate visual frame tags from the open image associated with each SKU.

Requires PyTorch, Pillow, NumPy, SciPy, transformers==4.51.3, sentencepiece, and protobuf.
Run with --preview 24 to print a sample without writing to the catalog.
"""

import argparse
import csv
import json
import random
import sqlite3
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageOps
from scipy import ndimage
from transformers import AutoModel, AutoProcessor

from enrich_catalog import refresh_skus


MODEL = "google/siglip2-base-patch16-224"
MODEL_REVISION = "75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2"
# Each value describes the frame itself, which can have a different color
# and transparency from its lenses.
ATTRIBUTES = {
    "frame_shape": {
        "Round": "glasses with nearly circular lens rims",
        "Square": "glasses with square lens rims, about as tall as they are wide",
        "Rectangle": "glasses with wide, horizontal rectangular lens rims",
        "Cat Eye": "cat-eye glasses with distinct upswept outer corners",
        "Aviator": "aviator glasses with teardrop-shaped lenses, pilot frame",
        "Wayfarer": "wayfarer glasses with trapezoidal lens rims",
        "Oval": "glasses with horizontally elongated oval lens rims",
        "Geometric": "glasses with angular polygonal, hexagonal or octagonal lens rims",
        "Browline": "browline glasses with a prominent dark upper rim and a thin lower rim",
        "Butterfly": "butterfly glasses with wide outer edges and flared lens rims",
        "Clubmaster": "classic Clubmaster glasses with a thick upper brow and thin metal lower rims",
    },
    "frame_thickness": {
        "Thin": "glasses with very thin, delicate wire-like rims",
        "Medium": "glasses with moderately thick rims",
        "Thick": "glasses with thick chunky rims",
        "Oversized": "glasses with extra-thick, bold, oversized rims",
    },
    "frame_color": {
        label: f"glasses with {description} rims around the lenses"
        for label, description in {
            "Black": "black", "Brown": "brown", "Gold": "gold-colored metal",
            "Silver": "silver-colored metal", "Grey": "gray", "Blue": "blue",
            "Green": "green", "Red": "red", "Pink": "pink", "White": "white",
            "Transparent": "clear colorless plastic", "Multicolor": "multicolored",
        }.items()
    },
    "color_pattern": {
        "Solid": "glasses with a plain single-color frame",
        "Gradient": "glasses with an ombre gradient on the rim of the frame",
        "Two-Tone": "glasses with two different colors on the frame",
        "Tortoiseshell": "glasses with a tortoiseshell pattern on the frame",
        "Color-Blocked": "glasses with sharply divided blocks of color on the frame",
        "Printed": "glasses with a decorative print on the frame",
    },
    "frame_finish": {
        "Glossy": "glasses with a glossy polished reflective frame",
        "Matte": "glasses with a matte non-reflective frame",
        "Satin": "glasses with a softly lustrous satin frame",
        "Brushed": "glasses with a brushed metal surface on the frame",
        "Metallic": "glasses with a shiny metallic finish on the frame",
    },
    "frame_transparency": {
        "Transparent": "glasses with a fully clear see-through plastic frame",
        "Translucent": "glasses with a frosted light-transmitting translucent frame",
        "Opaque": "glasses with opaque rims that cannot be seen through",
        "Semi-Transparent": "glasses with a partially transparent tinted plastic frame",
    },
    "frame_texture": {
        "Smooth": "glasses with a plain smooth frame surface",
        "Textured": "glasses with a rough or grainy texture on the frame surface",
        "Patterned": "glasses with a decorative patterned frame surface",
        "Ribbed": "glasses with visible raised ribs on the frame surface",
        "Marble": "glasses with swirling marble veins on the frame surface",
        "Woodgrain": "glasses with a visible woodgrain texture on the frame",
    },
    "frame_construction": {
        "Full Rim": "full-rim glasses with a frame surrounding each entire lens",
        "Half Rim": "semi-rimless glasses with a top rim and no visible lower rim",
        "Rimless": "rimless glasses with exposed lens edges and no rims around the lenses",
    },
    "bridge_type": {
        "Standard Bridge": "glasses with a simple standard bridge between the lenses",
        "Keyhole Bridge": "glasses with a keyhole-shaped cutout in the nose bridge",
        "Saddle Bridge": "glasses with a molded saddle bridge resting on the nose",
        "Adjustable Nose Pads": "glasses with adjustable nose pads mounted on separate arms",
    },
    "nose_pad_type": {
        "Integrated": "glasses with molded nose pads integrated into the frame",
        "Adjustable": "glasses with separate adjustable nose pads on small metal arms",
    },
    "frame_material": {
        "Plastic": "glasses with a visibly plastic frame",
        "Metal": "glasses with a visibly metal frame and wire rims",
        "Combination": "glasses with a visibly mixed plastic and metal frame",
    },
}
UNOBSERVABLE = {
    "frame_size": "requires measurements or a physical scale",
    "temple_style": "requires a usable view of the temples",
    "temple_thickness": "requires a usable view of the temples",
    "gender_targeting": "requires product metadata",
}
# These gates use model logit margins, not calibrated probabilities.
# Narrow visual distinctions and inferred material use stricter gates.
MIN_MARGIN = {
    "frame_shape": 0.30,
    "frame_thickness": 0.52,
    "frame_color": 0.38,
    "color_pattern": 0.55,
    "frame_finish": 1.15,
    "frame_transparency": 0.75,
    "frame_texture": 1.05,
    "frame_construction": 0.45,
    "bridge_type": 1.0,
    "nose_pad_type": 1.2,
    "frame_material": 1.15,
}
PROMPT_TEMPLATES = ("a product photo of {}.", "a close-up photo of {}.")
REFERENCE_WEIGHT = {
    "frame_shape": 2.5,
    "frame_thickness": 1.6,
    "frame_color": 1.4,
    "color_pattern": 1.5,
    "frame_construction": 2.0,
}
FRONT_IMAGES = """
    SELECT images.sku, images.path, skus.category
    FROM images JOIN skus USING (sku)
    WHERE images.view_code = 0 AND images.image_type = 'open'
    ORDER BY images.sku
"""


def prepare_crops(path):
    with Image.open(path) as source:
        source.draft("RGB", (576, 288))
        image = ImageOps.exif_transpose(source).convert("RGB")
    image.thumbnail((640, 640))
    rgb = np.asarray(image, dtype=np.int16)
    corners = np.concatenate(
        [rgb[:8, :8], rgb[-8:, :8], rgb[:8, -8:], rgb[-8:, -8:]]
    )
    background = np.median(corners.reshape(-1, 3), axis=0)
    foreground = np.max(np.abs(rgb - background), axis=-1) >= 15
    rows = np.flatnonzero(foreground.sum(axis=1) >= 3)
    cols = np.flatnonzero(foreground.sum(axis=0) >= 3)
    if len(rows) and len(cols):
        image = image.crop((cols[0], rows[0], cols[-1] + 1, rows[-1] + 1))

    crops = []
    for fill in (0.93, 0.75):
        side = max(image.size)
        inner = ImageOps.contain(image, (round(side * fill), round(side * fill)), Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", (side, side), tuple(background.astype(int)))
        canvas.paste(inner, ((side - inner.width) // 2, (side - inner.height) // 2))
        crops.append(canvas)
    return crops


def unit(features):
    return torch.nn.functional.normalize(features.float(), dim=-1)


def load_references():
    reference_file = Path(__file__).with_name("frame_tag_reference.csv")
    with reference_file.open(newline="", encoding="utf-8") as file:
        return {
            row.pop("path"): {attribute: value for attribute, value in row.items() if value}
            for row in csv.DictReader(file)
        }


def reference_votes(embedding, candidates, references):
    if not candidates:
        return {}
    similarities = np.stack([feature for _, feature in candidates]) @ embedding
    nearest = np.argsort(similarities)[-7:][::-1]
    close = similarities[nearest] >= 0.75
    if not close.any():
        return {}
    nearest = nearest[close]
    weights = np.exp(22 * (similarities[nearest] - similarities[nearest[0]]))
    weights /= weights.sum()
    votes = {}
    for position, weight in zip(nearest, weights):
        path, _ = candidates[position]
        for attribute, label in references[path].items():
            votes.setdefault(attribute, Counter())[label] += weight
    return votes


def measure_eyeglass_rims(path):
    with Image.open(path) as source:
        source.draft("RGB", (512, 256))
        image = source.convert("RGB")
    image.thumbnail((520, 520))
    rgb = np.asarray(image, dtype=np.int16)
    hsv = np.asarray(image.convert("HSV"))
    background = np.median(rgb[:8, :8].reshape(-1, 3), axis=0)
    contrast = np.max(np.abs(rgb - background), axis=-1)
    mask = ndimage.binary_closing(contrast >= 13, iterations=2)
    holes, _ = ndimage.label(ndimage.binary_fill_holes(mask) & ~mask)
    counts = np.bincount(holes.ravel())
    if len(counts) < 3:
        return {}
    counts[0] = 0
    lenses = []
    for idx in counts.argsort()[-2:]:
        if counts[idx] < 0.025 * mask.size:
            return {}
        y, x = np.nonzero(holes == idx)
        width = x.max() - x.min() + 1
        height = y.max() - y.min() + 1
        if not 0.85 <= width / height <= 2.7:
            return {}

        columns = np.linspace(*np.percentile(x, [30, 70]), 19).round().astype(int)
        edge_thickness = []
        edge_contrast = []
        edge_pixels = []
        for col in np.unique(columns):
            inside = np.flatnonzero(holes[:, col] == idx)
            if len(inside) < height * 0.35:
                continue
            top, bottom = inside[0], inside[-1] + 1
            upper = np.flatnonzero(~mask[:top, col])
            lower = np.flatnonzero(~mask[bottom:, col])
            if not len(upper) or not len(lower) or top <= upper[-1] + 1 or not lower[0]:
                continue
            a, b = upper[-1] + 1, bottom + lower[0]
            edge_thickness.append((top - a, b - bottom))
            edge_contrast.append((contrast[a:top, col].max(), contrast[bottom:b, col].max()))
            edge_pixels.extend((hsv[(a + top) // 2, col], hsv[(bottom + b) // 2, col]))
        if len(edge_thickness) < 8:
            return {}
        lenses.append((x.mean(), width, height, edge_thickness, edge_contrast, edge_pixels))

    left, right = sorted(lenses, key=lambda lens: lens[0])
    if (
        right[0] - left[0] < 0.85 * max(left[1], right[1])
        or min(left[1], right[1]) / max(left[1], right[1]) < 0.78
        or min(left[2], right[2]) / max(left[2], right[2]) < 0.78
    ):
        return {}
    ratio = np.mean([np.median(lens[3]) / lens[2] for lens in lenses])
    evidence = {"rim_thickness_ratio": round(float(ratio), 4)}
    if all(min(np.median(lens[4], axis=0)) >= 48 and min(np.median(lens[3], axis=0)) >= 3 for lens in lenses):
        evidence["frame_construction"] = "Full Rim"
    if ratio < 0.056:
        evidence["frame_thickness"] = "Thin"
    elif ratio < 0.091:
        evidence["frame_thickness"] = "Medium"
    elif ratio < 0.155:
        evidence["frame_thickness"] = "Thick"
    else:
        evidence["frame_thickness"] = "Oversized"

    lens_colors = [np.asarray(lens[5]).T for lens in lenses]
    dark_neutral = [np.mean((saturation <= 110) & (value <= 55)) for _, saturation, value in lens_colors]
    if min(dark_neutral) >= 0.8:
        evidence["frame_color"] = "Black"
    for low, high, label in ((19, 41, "Yellow"), (67, 126, "Green"), (135, 172, "Blue"), (183, 205, "Purple")):
        agreement = [
            np.mean((hue >= low) & (hue <= high) & (saturation >= 95) & (value >= 120))
            for hue, saturation, value in lens_colors
        ]
        if min(agreement) >= 0.80:
            evidence["frame_color"] = label
            break
    return evidence


@torch.inference_mode()
def score_images(rows, root, batch_size):
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    dtype = torch.float16 if device == "mps" else torch.float32
    print(f"Loading {MODEL} on {device}", file=sys.stderr, flush=True)
    processor = AutoProcessor.from_pretrained(MODEL, revision=MODEL_REVISION, use_fast=False)
    model = AutoModel.from_pretrained(MODEL, revision=MODEL_REVISION, torch_dtype=dtype).eval().to(device)
    prompts = [
        template.format(description)
        for labels in ATTRIBUTES.values() for description in labels.values()
        for template in PROMPT_TEMPLATES
    ]
    text_input = processor(
        text=prompts, padding="max_length", max_length=64, truncation=True, return_tensors="pt"
    ).to(device)
    text_features = unit(model.get_text_features(**text_input))
    scale = model.logit_scale.float().exp()
    bias = model.logit_bias.float()

    with ThreadPoolExecutor(max_workers=4) as workers:
        for start in range(0, len(rows), batch_size):
            batch = rows[start:start + batch_size]
            crops = list(workers.map(prepare_crops, (root / path for _, path, _ in batch)))
            image_input = processor(
                images=[crop for pair in crops for crop in pair], return_tensors="pt"
            )
            image_input = {key: value.to(device=device, dtype=dtype) for key, value in image_input.items()}
            features = unit(model.get_image_features(**image_input))
            logits = (features @ text_features.T * scale + bias).cpu().numpy()
            logits = logits.reshape(len(batch), 2, -1, len(PROMPT_TEMPLATES)).mean(axis=-1)
            embeddings = features.reshape(len(batch), 2, -1).mean(dim=1)
            yield from zip(batch, logits, unit(embeddings).cpu().numpy())
            if start == 0 or ((start // batch_size + 1) % 8 == 0) or start + batch_size >= len(rows):
                print(f"Scored {start + len(batch):,} / {len(rows):,} front images", file=sys.stderr, flush=True)


def select_tags(scores, bias, votes, geometry, reference):
    tags = {}
    evidence = {}
    offset = 0
    for attribute, choices in ATTRIBUTES.items():
        names = list(choices)
        adjusted = scores[:, offset:offset + len(names)].copy()
        raw_scores = adjusted.mean(axis=0)
        attribute_votes = votes.get(attribute, {})
        if attribute in REFERENCE_WEIGHT:
            # Reduce wording preferences seen on the reference set, then let
            # nearby, visually reviewed frames contribute to the ranking.
            adjusted -= 0.55 * bias[offset:offset + len(names)]
            adjusted += REFERENCE_WEIGHT[attribute] * np.array(
                [attribute_votes.get(name, 0.0) for name in names]
            )
        offset += len(names)
        mean_scores = adjusted.mean(axis=0)
        best, second = np.argsort(mean_scores)[-2:][::-1]
        candidate = names[best]
        margin = float(mean_scores[best] - mean_scores[second])
        agrees = bool(np.all(adjusted.argmax(axis=1) == best))
        supported = agrees and margin >= MIN_MARGIN[attribute]
        if attribute == "frame_shape" and candidate in {"Browline", "Clubmaster"}:
            supported &= attribute_votes.get(candidate, 0.0) >= 0.43
        if attribute == "frame_construction" and candidate != "Full Rim":
            supported &= attribute_votes.get(candidate, 0.0) >= 0.48
        if attribute == "frame_finish":
            supported &= candidate in {"Glossy", "Metallic"} and raw_scores[best] >= -0.3
        if attribute == "frame_texture":
            supported &= candidate in {"Smooth", "Patterned"} and raw_scores[best] >= -1.4
        if attribute == "frame_transparency":
            supported &= raw_scores[best] >= -2
        if attribute == "bridge_type":
            supported &= candidate == "Adjustable Nose Pads"
        if attribute == "nose_pad_type":
            supported &= raw_scores[best] >= -1.5

        label = candidate if supported else None
        method = "model_and_references" if attribute_votes else "model"
        if attribute in geometry:
            label = geometry[attribute]
            method = "rim_measurement"
        if attribute in reference:
            label = reference[attribute]
            method = "visual_reference"
        tags[attribute] = label
        evidence[attribute] = {
            "candidate": candidate,
            "alternative": names[second],
            "margin": round(margin, 3),
            "crops_agree": agrees,
            "method": method,
        }
        if attribute_votes:
            evidence[attribute]["reference_support"] = round(float(attribute_votes.get(candidate, 0.0)), 3)

    if "rim_thickness_ratio" in geometry:
        evidence["frame_thickness"]["rim_to_lens_ratio"] = geometry["rim_thickness_ratio"]
    if tags["frame_construction"] == "Rimless":
        tags["frame_thickness"] = None
        evidence["frame_thickness"]["reason"] = "rimless front"
    if tags["nose_pad_type"] != "Adjustable":
        tags["bridge_type"] = None
        evidence["bridge_type"]["reason"] = "bridge detail needs corroboration"
    if tags["color_pattern"] == "Tortoiseshell" and tags["frame_material"] == "Metal":
        tags["color_pattern"] = None
        evidence["color_pattern"]["reason"] = "pattern and visible material disagree"
    if tags["color_pattern"] in {"Tortoiseshell", "Printed"}:
        tags["frame_texture"] = "Patterned"
        evidence["frame_texture"]["method"] = "visible_color_pattern"
    if tags["frame_color"] == "Transparent" and tags["frame_transparency"] is None:
        tags["frame_transparency"] = "Transparent"
        evidence["frame_transparency"]["method"] = "visible_frame_color"

    for attribute, reason in UNOBSERVABLE.items():
        tags[attribute] = None
        evidence[attribute] = {"reason": reason}
    return tags, evidence


def tag_rows(scored, root):
    references = load_references()
    reference_scores = []
    by_category = {}
    for (_, path, category), scores, embedding in scored:
        if path in references:
            by_category.setdefault(category, []).append((path, embedding))
            reference_scores.append(scores.mean(axis=0))
    bias = np.median(reference_scores, axis=0) if reference_scores else 0 * scored[0][1][0]

    with ThreadPoolExecutor(max_workers=4) as workers:
        rim_evidence = workers.map(
            measure_eyeglass_rims,
            (root / path for (_, path, category), _, _ in scored if category == "eyeglasses"),
        )
        for row, scores, embedding in scored:
            _, path, category = row
            geometry = next(rim_evidence) if category == "eyeglasses" else {}
            votes = reference_votes(embedding, by_category.get(category, []), references)
            tags, evidence = select_tags(scores, bias, votes, geometry, references.get(path, {}))
            yield row, tags, evidence


def publish(db_path, rows, results):
    columns = tuple(ATTRIBUTES) + tuple(UNOBSERVABLE)
    tag_columns = ",\n".join(f"{column} TEXT" for column in columns)
    placeholders = ", ".join(["?"] * (len(columns) + 4))
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE")
        if db.execute(FRONT_IMAGES).fetchall() != rows:
            raise RuntimeError("The catalog changed during tagging. Run the tagger again.")
        db.execute("""
            CREATE TABLE IF NOT EXISTS frame_tags (
                sku INTEGER PRIMARY KEY,
                view_code INTEGER NOT NULL CHECK (view_code = 0),
                """ + tag_columns + """,
                model TEXT NOT NULL,
                evidence TEXT NOT NULL,
                FOREIGN KEY (sku, view_code) REFERENCES images(sku, view_code)
            )
        """)
        db.execute("DELETE FROM frame_tags")
        db.executemany(
            f"INSERT INTO frame_tags VALUES ({placeholders})",
            (
                (sku, 0, *(tags[column] for column in columns), f"{MODEL}@{MODEL_REVISION}", json.dumps(evidence))
                for sku, tags, evidence in results
            ),
        )
        refresh_skus(db)


def main():
    catalog_path = Path(__file__).resolve().parent.parent / "data" / "glasses_clean" / "catalog.sqlite3"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=catalog_path)
    parser.add_argument("--batch-size", type=int, default=24, help="number of SKUs per batch")
    parser.add_argument("--preview", type=int, default=0, help="sample this many SKUs without writing")
    args = parser.parse_args()
    if args.batch_size < 1 or args.preview < 0:
        parser.error("batch size must be positive and preview size must be nonnegative")
    if not args.catalog.is_file():
        parser.error(f"catalog does not exist: {args.catalog}")
    with closing(sqlite3.connect(args.catalog)) as db:
        rows = db.execute(FRONT_IMAGES).fetchall()
        sku_count = db.execute("SELECT COUNT(*) FROM skus").fetchone()[0]
    if not rows or len(rows) != sku_count:
        parser.error("catalog must have exactly one open image per SKU")

    selected_paths = set()
    if args.preview:
        selected_paths = {path for _, path, _ in random.Random(42).sample(rows, min(args.preview, len(rows)))}
        included_paths = selected_paths | load_references().keys()
        rows = [row for row in rows if row[1] in included_paths]

    scored = list(score_images(rows, args.catalog.parent, args.batch_size))
    results = []
    for (sku, path, category), tags, evidence in tag_rows(scored, args.catalog.parent):
        if path in selected_paths:
            print(json.dumps({"sku": sku, "path": path, "category": category, "tags": tags, "evidence": evidence}))
        results.append((sku, tags, evidence))
    if not args.preview:
        publish(args.catalog, rows, results)
        coverage = Counter(key for _, tags, _ in results for key, value in tags.items() if value is not None)
        print(json.dumps({"tagged_skus": len(results), "coverage": dict(coverage)}, indent=2))


if __name__ == "__main__":
    main()
