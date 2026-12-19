from io import BytesIO
import logging

from PIL import Image
from psycopg.types.json import Jsonb
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import Field

from auth import ORIGIN
from db import pool
from shop import Input, Product, Sku, Tool, get_product_details
from shop_profile import profile_user
from tryon_assets import FRAMES, FrameAssetError, frame_asset
from tryon_images import LAYOUT_VERSION, encode_portrait, place_frame, studio_layout


router = APIRouter(prefix="/api/try-on")
log = logging.getLogger(__name__)


class TryOnFrames(Input):
    skus: list[Sku] = Field(min_length=1, max_length=4)


def try_on_frames(connection, options, user, *, include_previews=False):
    portrait = portrait_snapshot(connection, user["id"]) if include_previews else None
    photo = portrait or connection.execute("""
        SELECT tryon_portrait IS NOT NULL AS ready, updated_at FROM profile_photos WHERE user_id = %s
    """, (user["id"],)).fetchone()
    ready = bool(portrait if include_previews else photo and photo["ready"])
    skus = list(dict.fromkeys(options.skus))
    variants = []
    previews = {}
    for sku in skus:
        product = get_product_details(connection, Product(sku=sku), user)
        variants.append({key: product[key] for key in ("sku", "category", "frame_color", "frame_shape", "image_url")})
        variant = variants[-1]
        variant["available"] = False
        if reason := product.get("try_on_unavailable_reason"):
            variant["reason"] = reason
            continue
        try:
            overlay, calibration = frame_asset(sku, product["image_url"], product["category"])
            variant["available"] = True
        except FrameAssetError as error:
            variant["reason"] = str(error)
        if portrait:
            try:
                previews[sku] = render_preview(portrait, overlay, calibration)
            except (OSError, ValueError):
                log.exception("Could not render try-on for SKU %s", sku)
                variant["reason"] = "This frame’s preview could not be rendered."
        elif ready:
            variant["preview_url"] = f"/api/try-on/{sku}/preview?v={photo['updated_at'].timestamp()}"
    result = {
        "portrait_ready": ready, "needs_photo_preparation": bool(photo and not ready), "items": variants,
        "try_on_url": f"{ORIGIN}/try-on?" + "&".join(f"sku={sku}" for sku in skus),
    }
    return (result, previews) if include_previews else result


TRYON_TOOLS = {
    "try_on_frames": Tool(
        "Try up to four eyeglass frames on the shopper’s prepared portrait. Sunglasses try-on is unavailable. Opens a private comparison page.",
        TryOnFrames, try_on_frames, account=True,
    ),
}


@router.get("/frames")
def available_frames():
    return {"skus": list(FRAMES)}


def portrait_snapshot(connection, user_id):
    row = connection.execute("""
        SELECT tryon_portrait, tryon_geometry, updated_at FROM profile_photos WHERE user_id = %s
    """, (user_id,)).fetchone()
    if not row or row["tryon_portrait"] is None or not row["tryon_geometry"]:
        return None
    geometry = row["tryon_geometry"]
    if geometry.get("layout") != LAYOUT_VERSION:
        # Reframe earlier headshots locally once. Their AI edit stays reusable.
        with Image.open(BytesIO(row["tryon_portrait"])) as image:
            portrait, geometry = studio_layout(image.convert("RGB"), geometry)
        encoded = encode_portrait(portrait)
        connection.execute("""
            UPDATE profile_photos SET tryon_portrait = %s, tryon_geometry = %s
            WHERE user_id = %s AND updated_at = %s
              AND tryon_geometry ->> 'layout' IS DISTINCT FROM %s
        """, (encoded, Jsonb(geometry), user_id, row["updated_at"], str(LAYOUT_VERSION)))
        row["tryon_portrait"], row["tryon_geometry"] = encoded, geometry
    return row


@router.get("/portrait")
def portrait(request: Request):
    with pool.connection() as connection:
        user = profile_user(connection, request)
        row = portrait_snapshot(connection, user["id"])
    if row is None:
        raise HTTPException(404, "Prepare a portrait in your account first.")
    return Response(bytes(row["tryon_portrait"]), media_type="image/png", headers={"X-Content-Type-Options": "nosniff"})


@router.get("/{sku}/preview")
def preview(sku: int, request: Request, v: str | None = None):
    with pool.connection() as connection:
        user = profile_user(connection, request)
        product = get_product_details(connection, Product(sku=sku), user)
        if reason := product.get("try_on_unavailable_reason"):
            raise HTTPException(422, reason)
        row = portrait_snapshot(connection, user["id"])
    if row is None:
        raise HTTPException(409, "Prepare a portrait in your account first.")
    if v and v != str(row["updated_at"].timestamp()):
        raise HTTPException(409, "The portrait changed. Reload the try-on page.")
    try:
        overlay, calibration = frame_asset(sku, product["image_url"], product["category"])
    except FrameAssetError as error:
        raise HTTPException(422, str(error)) from None
    return Response(render_preview(row, overlay, calibration),
                    media_type="image/png", headers={"X-Content-Type-Options": "nosniff"})


def render_preview(portrait, overlay, calibration):
    return place_frame(bytes(portrait["tryon_portrait"]), portrait["tryon_geometry"], overlay, calibration)
