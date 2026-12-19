"""Local portrait preparation and calibrated 2D frame compositing."""

from io import BytesIO
from math import atan2, cos, degrees, hypot, pi, sin
from pathlib import Path
from threading import Lock

from PIL import Image, ImageChops, ImageDraw, ImageFilter


ROOT = Path(__file__).parent
DIMENSION = 768
PORTRAIT_VERSION = 3
LAYOUT_VERSION = 3
TARGET_EYE_GAP = 196
TARGET_EYE_Y = 367
FACE_OVAL = (10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288,
             397, 365, 379, 378, 400, 377, 152, 148, 176, 149, 150,
             136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109)
_landmarker = None
_segmenter = None
_model_lock = Lock()


class PortraitError(ValueError):
    pass


def analyze_face(photo, *, frontal=False):
    # Load the local landmark model only when preparing a portrait.
    import mediapipe as mp
    import numpy as np
    from mediapipe.tasks.python import BaseOptions, vision

    global _landmarker
    with _model_lock:
        if _landmarker is None:
            _landmarker = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
                base_options=BaseOptions(model_asset_path=str(ROOT / "models" / "face_landmarker.task")),
                num_faces=2, output_facial_transformation_matrixes=True,
            ))
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(photo))
        result = _landmarker.detect(image)
    if len(result.face_landmarks) != 1:
        raise PortraitError("Choose a clear photo with one person’s face visible.")
    points = [(point.x * photo.width, point.y * photo.height) for point in result.face_landmarks[0]]
    left, right = sorted([points[468], points[473]])
    dx, dy = right[0] - left[0], right[1] - left[1]
    gap = hypot(dx, dy)
    if gap < min(photo.size) * 0.10 or gap < 35:
        raise PortraitError("Choose a closer photo where both eyes are visible.")
    if frontal:
        matrix = result.facial_transformation_matrixes[0]
        yaw = degrees(atan2(-matrix[2, 0], hypot(matrix[0, 0], matrix[1, 0])))
        pitch = degrees(atan2(matrix[2, 1], matrix[2, 2]))
        if abs(yaw) > 12 or abs(pitch) > 15 or abs(degrees(atan2(dy, dx))) > 8:
            raise PortraitError("The AI edit didn’t produce a straight-on portrait. Try a photo taken closer to eye level.")
    return points, left, right, gap


def white_background(photo):
    import mediapipe as mp
    import numpy as np
    from mediapipe.tasks.python import BaseOptions, vision

    global _segmenter
    rgb = np.ascontiguousarray(photo)
    with _model_lock:
        if _segmenter is None:
            _segmenter = vision.ImageSegmenter.create_from_options(vision.ImageSegmenterOptions(
                base_options=BaseOptions(model_asset_path=str(ROOT / "models" / "selfie_segmenter.tflite")),
                output_confidence_masks=True,
            ))
        result = _segmenter.segment(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
        confidence = np.array(result.confidence_masks[0].numpy_view(), copy=True).reshape(rgb.shape[:2])
    coverage = np.clip((confidence - 0.18) / 0.70, 0, 1)
    coverage = coverage * coverage * (3 - 2 * coverage)
    background = rgb[confidence < 0.04]
    if len(background):
        old_matte = np.median(background, axis=0).astype(np.float32)
    else:
        old_matte = np.full(3, 255, dtype=np.float32)
    alpha = coverage[..., None]
    # Remove the old studio matte from partially covered hair and shoulder pixels.
    subject = np.clip((rgb.astype(np.float32) - old_matte * (1 - alpha)) / np.maximum(alpha, 0.12), 0, 255)
    composited = subject * alpha + 255 * (1 - alpha)
    return Image.fromarray(np.rint(composited).astype("uint8"))


def studio_layout(photo, geometry):
    if geometry.get("layout") == LAYOUT_VERSION:
        return photo, geometry
    left, right = geometry["left"], geometry["right"]
    center_x, center_y = (left[0] + right[0]) / 2, (left[1] + right[1]) / 2
    dx, dy = right[0] - left[0], right[1] - left[1]
    length = hypot(dx, dy)
    scale = TARGET_EYE_GAP / length
    c, s = dx / length, dy / length
    target_x = DIMENSION / 2
    target_y = TARGET_EYE_Y
    white = white_background(photo)
    # Earlier portraits can have the top of the hair already cropped. Keep that
    # edge at the canvas boundary, rather than exposing a flat cut in the portrait.
    crown = white.crop((photo.width // 4, 0, photo.width * 3 // 4, 3)).convert("L")
    dark_edge = sum(crown.histogram()[:190])
    if dark_edge > crown.width * crown.height * 0.08:
        target_y = min(target_y, scale * (c * center_y - abs(s) * photo.width * 0.25) - 2)

    def transform(point):
        x, y = point[0] - center_x, point[1] - center_y
        return [target_x + scale * (c * x + s * y), target_y + scale * (-s * x + c * y)]

    inverse = (c / scale, -s / scale, center_x - (c * target_x - s * target_y) / scale,
               s / scale, c / scale, center_y - (s * target_x + c * target_y) / scale)
    portrait = white.transform((DIMENSION, DIMENSION), Image.Transform.AFFINE, inverse,
                                                  Image.Resampling.BICUBIC, fillcolor=(255, 255, 255))
    # Tame highlights and gently lift shadows on the saved base only.
    luma, chroma_blue, chroma_red = portrait.convert("YCbCr").split()
    fill = luma.point([max(0, min(255, round(value + 7 * sin(value * pi / 255) * (1 - 2 * value / 255))))
                       for value in range(256)])
    portrait = Image.merge("YCbCr", (fill, chroma_blue, chroma_red)).convert("RGB")
    return portrait, {
        **geometry, "layout": LAYOUT_VERSION, "left": transform(left), "right": transform(right),
        "oval": [transform(point) for point in geometry["oval"]],
    }


def prepare_portrait(photo):
    points, left, right, _ = analyze_face(photo, frontal=True)
    portrait, geometry = studio_layout(photo, {
        "version": PORTRAIT_VERSION, "left": left, "right": right,
        "oval": [points[index] for index in FACE_OVAL],
    })
    return encode_portrait(portrait), geometry


def encode_portrait(portrait):
    output = BytesIO()
    portrait.save(output, "PNG", compress_level=3)
    return output.getvalue()


def draw_temples(portrait, aligned, face_mask, silhouette, eye_y):
    import numpy as np

    width, height = portrait.size
    frame = np.asarray(aligned)
    profile = np.asarray(face_mask)
    temples = Image.new("RGBA", portrait.size)
    draw = ImageDraw.Draw(temples)
    box = silhouette.getbbox()
    if not box:
        return
    for direction, edge in ((-1, box[0]), (1, box[2] - 1)):
        x0, x1 = max(0, edge - 13), min(width, edge + 14)
        y0, y1 = max(0, round(eye_y - 42)), min(height, round(eye_y + 16))
        patch = frame[y0:y1, x0:x1]
        opaque = patch[..., 3] > 200
        ys, xs = np.nonzero(opaque)
        if not len(xs):
            continue
        hinge_x = round(x0 + float(np.median(xs)))
        hinge_y = round(y0 + float(np.median(ys)))
        face_row = np.flatnonzero(profile[min(max(0, hinge_y + 6), height - 1)] > 0)
        if not len(face_row):
            continue
        end_x = int(face_row[0] if direction < 0 else face_row[-1])
        distance = (end_x - hinge_x) * direction
        if distance < 5:
            continue
        end_x = hinge_x + direction * min(distance + 2, 31)
        end_y = hinge_y + 5
        top_color = np.median(patch[opaque, :3], axis=0)
        shade = tuple(round(component * 0.56 + 9) for component in top_color)
        half_width = max(2, min(4, (int(ys.max()) - int(ys.min())) // 4))
        draw.polygon([(hinge_x - 2 * direction, hinge_y - half_width),
                      (end_x, end_y - 1), (end_x, end_y + 2),
                      (hinge_x - 2 * direction, hinge_y + half_width)], fill=(*shade, 160))
    temples.putalpha(ImageChops.multiply(temples.getchannel("A"), face_mask.filter(ImageFilter.GaussianBlur(2))))
    portrait.alpha_composite(temples.filter(ImageFilter.GaussianBlur(0.6)))


def blend_frame_lighting(frame, portrait, y):
    import numpy as np

    rgba = np.array(frame)
    light = np.asarray(portrait.convert("L").filter(ImageFilter.GaussianBlur(42)), dtype=np.float32)
    tone = 0.94 + np.clip((light - 80) / 175, 0, 1) * 0.10
    upper = np.exp(-((np.arange(frame.height, dtype=np.float32) - (y - 26)) / 22) ** 2)
    values = rgba[..., :3].astype(np.float32)
    values = values * tone[..., None] + (255 - values) * (0.018 * upper[:, None, None])
    rgba[..., :3] = np.rint(np.clip(values, 0, 255)).astype(np.uint8)
    return Image.fromarray(rgba)


def place_frame(portrait_bytes, geometry, overlay, calibration):
    with Image.open(BytesIO(portrait_bytes)) as base:
        portrait = base.convert("RGBA")
    with Image.open(BytesIO(overlay)) as image:
        frame = image.convert("RGBA")

    src_a, src_b = calibration["left"], calibration["right"]
    dst_a, dst_b = geometry["left"], geometry["right"]
    sx, sy = src_b[0] - src_a[0], src_b[1] - src_a[1]
    dx, dy = dst_b[0] - dst_a[0], dst_b[1] - dst_a[1]
    angle = atan2(dy, dx) - atan2(sy, sx)
    face_x = [point[0] for point in geometry["oval"]]
    bounds = frame.getchannel("A").getbbox()
    face_width = max(face_x) - min(face_x)
    ratio = max(hypot(sx, sy) / (hypot(dx, dy) * 1.12), (bounds[2] - bounds[0]) / (face_width * 1.20))
    ratio /= 0.97  # Reduce the rendered frame size by 3% around its center.
    a, b = cos(angle) * ratio, sin(angle) * ratio
    source_x, source_y = (src_a[0] + src_b[0]) / 2, (src_a[1] + src_b[1]) / 2
    x, y = (dst_a[0] + dst_b[0]) / 2, (dst_a[1] + dst_b[1]) / 2 + 4
    inverse = (a, b, source_x - a * x - b * y, -b, a, source_y + b * x - a * y)
    aligned = frame.transform(portrait.size, Image.Transform.AFFINE, inverse, Image.Resampling.BICUBIC)
    silhouette = aligned.getchannel("A")
    aligned_box = silhouette.getbbox()
    if aligned_box is None:
        return encode_preview(portrait)
    face_mask = Image.new("L", portrait.size)
    ImageDraw.Draw(face_mask).polygon([tuple(point) for point in geometry["oval"]], fill=255)
    face_mask = face_mask.filter(ImageFilter.GaussianBlur(4))

    # Cast contact shadows only where the front touches the nose or the temple
    # joints. The lower rims sit away from the cheeks and should not draw a band.
    contact = Image.new("L", portrait.size)
    light = ImageDraw.Draw(contact)
    for cx, cy, rx, ry, opacity in (
        (x, y, 24, 27, 255),
        (aligned_box[0] + 8, y - 18, 19, 18, 180),
        (aligned_box[2] - 8, y - 18, 19, 18, 180),
    ):
        light.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=opacity)
    rim = silhouette.point(lambda value: round(max(0, (value - 160) * 255 / 95)))
    rim = ImageChops.multiply(rim, contact.filter(ImageFilter.GaussianBlur(4)))
    shadow = Image.new("L", portrait.size)
    shadow.paste(rim, (1, 3))
    shadow = shadow.filter(ImageFilter.GaussianBlur(2.5)).point(lambda value: round(value * 0.29))
    shade = Image.new("RGBA", portrait.size, (41, 27, 25, 0))
    shade.putalpha(ImageChops.multiply(shadow, face_mask))
    portrait.alpha_composite(shade)

    draw_temples(portrait, aligned, face_mask, silhouette, y)
    portrait.alpha_composite(blend_frame_lighting(aligned, portrait, y))
    return encode_preview(portrait)


def encode_preview(portrait):
    output = BytesIO()
    portrait.convert("RGB").save(output, "PNG", compress_level=2)
    return output.getvalue()
