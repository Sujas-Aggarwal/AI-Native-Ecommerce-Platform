"""Prepare transparent frame fronts from the existing catalog photography."""

import json
import os
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError


ASSETS = Path(__file__).parent / "try-on-assets"
if not ASSETS.is_dir():
    ASSETS = Path(__file__).parent.parent / "assets" / "try-on"
FRAMES = {int(sku): data for sku, data in json.loads((ASSETS / "frames.json").read_text()).items()}
CATALOG_ROOT = Path(os.getenv("CATALOG_IMAGES", "/catalog-images")).resolve()


SUNGLASSES_UNAVAILABLE = "Try-on isn’t available for sunglasses yet."


class FrameAssetError(ValueError):
    pass


def lens_openings(mask):
    # A lens opening is a large, enclosed background component on each side.
    width = mask.shape[1]
    _, labels, stats, _ = cv2.connectedComponentsWithStats(255 - mask, connectivity=8)
    openings = [None, None]
    areas = [0, 0]
    for label, (x, y, w, h, area) in enumerate(stats[1:], 1):
        middle = x + w / 2
        side = int(middle >= width / 2)
        if (x == 0 or y == 0 or x + w == width or y + h == mask.shape[0]
                or w < width * 0.16 or h < mask.shape[0] * 0.38 or area < areas[side]):
            continue
        ys, xs = np.nonzero(labels == label)
        hull = cv2.convexHull(np.column_stack((xs, ys)).astype(np.int32))
        if cv2.contourArea(hull) > area * 1.75:
            continue
        openings[side] = hull
        areas[side] = area
    return openings


def tint_regions(mask):
    # For tinted lenses without visible openings, use the interior of each rim.
    height, width = mask.shape
    distance = cv2.distanceTransform(mask, cv2.DIST_L2, 3)
    inset = max(3, round(height * 0.08))
    regions = np.zeros_like(mask)
    centers = []
    for left, right in ((0, round(width * 0.44)), (round(width * 0.56), width)):
        half = distance[:, left:right]
        y, x = np.nonzero(half >= inset)
        if x.size < width * height * 0.09:
            raise FrameAssetError("The lenses are too hard to separate from this catalog photo.")
        centers.append((float(x.mean() + left), float(y.mean())))
        regions[y, x + left] = 255
    return centers, regions


def lens_tint(photo, region):
    # Use each lens's median color at a given height so the arms behind it
    # do not transfer onto the face, while retaining vertical lens gradients.
    height, width = region.shape
    tint = np.zeros_like(photo)
    for half in (slice(0, width // 2), slice(width // 2, width)):
        lens = region[:, half] > 0
        visible_rows = np.flatnonzero(lens.any(axis=1))
        if visible_rows.size == 0:
            continue
        values = np.array([np.median(photo[row, half][lens[row]], axis=0) for row in visible_rows])
        row_colors = np.column_stack([np.interp(np.arange(height), visible_rows, values[:, channel])
                                      for channel in range(3)]).astype(np.float32)
        tint[:, half] = cv2.GaussianBlur(row_colors[:, None], (1, 13), 0)
    return tint


def edge_matte(photo, background, distance, shape, lenses, threshold):
    # Estimate the solid rim color near each edge pixel, then solve for coverage
    # against its local catalog backdrop. This keeps the white fringe out of the PNG.
    near = cv2.dilate(shape, np.ones((3, 3), np.uint8)) > 0
    body = (shape > 0) & (lenses == 0)
    core = (cv2.distanceTransform(body.astype(np.uint8), cv2.DIST_L2, 3) > 1.3) & (distance > threshold + 14)
    alpha = np.clip((distance - 3) / 34, 0, 1)
    if np.any(core):
        edge_distance, nearest = cv2.distanceTransformWithLabels(
            (~core).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL,
        )
        palette = np.zeros((nearest.max() + 1, 3), dtype=np.float32)
        palette[nearest[core]] = photo[core]
        direction = palette[nearest] - background
        strength = (direction ** 2).sum(axis=2)
        coverage = ((photo - background) * direction).sum(axis=2) / np.maximum(strength, 1)
        # Let translucent or differently colored sections retain their own tones.
        predicted = background + np.clip(coverage, 0, 1)[..., None] * direction
        similar = np.max(np.abs(predicted - photo), axis=2) < 20
        use_estimate = (edge_distance < 6) & (strength > 500) & similar
        alpha = np.where(use_estimate, np.clip(coverage, 0, 1), alpha)
    alpha *= near
    colors = np.clip((photo - background * (1 - alpha[..., None])) /
                     np.maximum(alpha[..., None], 0.05), 0, 255)
    return colors, alpha


def remove_floor_reflections(alpha, support, openings):
    """Limit each underside to its curved rim and reject long horizontal reflections."""
    height = alpha.shape[0]
    rows = np.arange(height)[:, None]
    result = alpha.copy()
    for hull in openings:
        if hull is None:
            continue
        x, y, lens_width, lens_height = cv2.boundingRect(hull)
        lens = np.zeros((height, lens_width), np.uint8)
        cv2.fillConvexPoly(lens, hull - np.array([x, 0]), 1)
        bottom = np.argmax(lens[::-1], axis=0)
        bottom = height - 1 - bottom

        # Estimate rim depth on the rising sides, away from the flat catalog floor.
        reach = max(5, round(lens_height * 0.12))
        samples = []
        for start, end in ((0.18, 0.36), (0.64, 0.82)):
            for column in range(round(lens_width * start), round(lens_width * end)):
                edge = bottom[column]
                ray = support[edge + 1:min(height, edge + reach + 1), x + column]
                if ray.size:
                    run = np.flatnonzero(~ray)
                    depth = int(run[0]) if run.size else ray.size
                    if 0 < depth < reach:
                        samples.append(depth)
        if len(samples) < max(4, lens_width // 15):
            continue
        rim_depth = float(np.percentile(samples, 65))
        below = rows - bottom[None, :]
        section = result[:, x:x + lens_width]
        contour = cv2.GaussianBlur(bottom.astype(np.float32)[None, :], (9, 1), 2).ravel()
        slope = np.abs(np.gradient(contour))
        progress = np.arange(lens_width) / max(lens_width - 1, 1)
        central = np.clip((np.minimum(progress, 1 - progress) - 0.07) / 0.10, 0, 1)
        trim_strength = central * np.clip((1.55 - slope) / 0.85, 0, 1)
        # A given rim thickness occupies more rows on the steep side of a lens.
        vertical_depth = rim_depth * np.sqrt(1 + slope ** 2)
        envelope = np.clip((vertical_depth + 2.5 - below) / 1.5, 0, 1)

        # A reflected floor line remains flat across many columns while the rim
        # curves. Include its ends, which can run past the width of the opening.
        pad = round(lens_width * 0.12)
        left, right = max(0, x - pad), min(alpha.shape[1], x + lens_width + pad)
        local = slice(x - left, x - left + lens_width)
        floor_band = rows >= int(bottom.max()) + max(1, round(rim_depth * 0.2))
        underside = ((alpha[:, left:right] > 0.07) & floor_band).astype(np.uint8)
        underside[:, local] &= (below > 0)
        flat = cv2.morphologyEx(
            underside, cv2.MORPH_OPEN, np.ones((1, max(13, round(lens_width * 0.19))), np.uint8),
        )
        flat = (cv2.dilate(flat, np.ones((3, 1), np.uint8)) != 0) & floor_band
        physical_rim = (below <= np.maximum(1.5, vertical_depth * 0.75)) | (
            (section >= 0.80) & (below <= vertical_depth + 1.0)
        )
        horizontal = flat[:, local] & ~physical_rim
        envelope[horizontal] = 0
        trim = np.where(horizontal & (below > vertical_depth + 2), 1, trim_strength)
        result[:, x:x + lens_width] = section * (1 - trim * (1 - envelope))
        result[:, left:x][flat[:, :x - left]] = 0
        result[:, x + lens_width:right][flat[:, x + lens_width - left:]] = 0
    return result


def extract_frame(source, *, tinted):
    try:
        with Image.open(source) as image:
            photo = ImageOps.exif_transpose(image).convert("RGB")
            photo.thumbnail((800, 440), Image.Resampling.LANCZOS)
    except (OSError, UnidentifiedImageError) as error:
        raise FrameAssetError("This catalog photo could not be opened.") from error

    rgb = np.asarray(photo).astype(np.float32)
    height, width = rgb.shape[:2]
    margin = max(4, width // 30)
    corners = np.concatenate([rgb[y:y + margin, x:x + margin].reshape(-1, 3)
                              for y in (0, height - margin) for x in (0, width - margin)])
    matte = np.median(corners, axis=0)
    noise = np.percentile(np.max(np.abs(corners - matte), axis=1), 95)
    if matte.min() < 185 or noise > 22:
        raise FrameAssetError("This front photo needs a cleaner background for try-on.")
    # Front views have plain margins. Track gradual shifts in that matte across the image.
    left_matte = cv2.GaussianBlur(np.median(rgb[:, :margin], axis=1).astype(np.float32)[:, None], (1, 17), 0)
    right_matte = cv2.GaussianBlur(np.median(rgb[:, -margin:], axis=1).astype(np.float32)[:, None], (1, 17), 0)
    across = np.linspace(0, 1, width, dtype=np.float32)[None, :, None]
    background = left_matte * (1 - across) + right_matte * across
    difference = np.max(np.abs(rgb - background), axis=2)
    threshold = max(12, noise + 7)
    raw = (difference >= threshold).astype(np.uint8) * 255
    closed = cv2.morphologyEx(raw, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(closed, connectivity=8)
    if len(stats) < 2:
        raise FrameAssetError("The frame is too faint to separate cleanly.")
    label = int(np.argmax(stats[1:, cv2.CC_STAT_AREA])) + 1
    x, y, w, h, _ = stats[label]
    if w < width * 0.5 or h < 26 or not 1.7 <= w / h <= 6:
        raise FrameAssetError("The front of this frame could not be isolated cleanly.")

    x0, y0, x1, y1 = max(0, x - 3), max(0, y - 3), min(width, x + w + 3), min(height, y + h + 3)
    crop = np.s_[y0:y1, x0:x1]
    current = (labels[crop] == label).astype(np.uint8) * 255
    photo_rgb = rgb[crop]
    diff = difference[crop]
    holes = lens_openings(current)
    if all(hull is not None for hull in holes):
        lens_area = np.zeros_like(current)
        centers = []
        for hull in holes:
            moments = cv2.moments(hull)
            centers.append((moments["m10"] / moments["m00"], moments["m01"] / moments["m00"]))
            cv2.fillConvexPoly(lens_area, hull, 255)
        # A convex opening includes the arm tips protruding into that opening.
        glass_alpha = None
    elif tinted:
        centers, lens_area = tint_regions(current)
        glass_alpha = cv2.GaussianBlur(lens_area, (7, 7), 1.5).astype(np.float32) / 255
    else:
        raise FrameAssetError("This frame’s lens openings could not be separated cleanly.")

    left, right = centers
    if not 0.36 * w <= right[0] - left[0] <= 0.72 * w or abs(right[1] - left[1]) > 0.15 * h:
        raise FrameAssetError("This catalog photo could not be aligned as a straight-on frame.")

    colors, alpha = edge_matte(photo_rgb, background[crop], diff, current, lens_area, threshold)
    if glass_alpha is None:
        clear = cv2.GaussianBlur(lens_area, (3, 3), 0.6).astype(np.float32) / 255
        alpha *= 1 - clear
        alpha = remove_floor_reflections(alpha, diff >= threshold, holes)
    else:
        tint = lens_tint(photo_rgb, lens_area)
        tint_luma = tint @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
        transmittance = np.clip(0.12 + tint_luma / 510, 0.14, 0.48)
        alpha *= 1 - transmittance * glass_alpha
        colors = colors * (1 - glass_alpha[..., None]) + tint * glass_alpha[..., None]
    if float(alpha.max()) < 0.45:
        raise FrameAssetError("This frame is too faint to render cleanly.")
    rgba = np.dstack((colors, alpha * 255)).astype(np.uint8)
    output = BytesIO()
    Image.fromarray(rgba).save(output, "PNG")
    return output.getvalue(), {"left": left, "right": right}


@lru_cache(maxsize=160)
def cached_extraction(path, modified, tinted):
    # Cache only catalog assets. Keep them separate from all user photos.
    try:
        return extract_frame(path, tinted=tinted)
    except FrameAssetError as error:
        return str(error)


@lru_cache(maxsize=len(FRAMES))
def curated_frame(sku):
    return (ASSETS / f"{sku}.png").read_bytes(), FRAMES[sku]


def frame_asset(sku, image_url, category):
    if category == "sunglasses":
        raise FrameAssetError(SUNGLASSES_UNAVAILABLE)
    if sku in FRAMES:
        return curated_frame(sku)
    if not image_url or not image_url.startswith("/images/"):
        raise FrameAssetError("This frame has no front photo.")
    path = (CATALOG_ROOT / image_url.removeprefix("/images/")).resolve()
    if not path.is_relative_to(CATALOG_ROOT):
        raise FrameAssetError("This catalog photo is unavailable.")
    try:
        modified = path.stat().st_mtime_ns
    except OSError as error:
        raise FrameAssetError("This catalog photo is unavailable.") from error
    result = cached_extraction(path, modified, category == "sunglasses")
    if isinstance(result, str):
        raise FrameAssetError(result)
    return result
