from io import BytesIO

from fastapi import APIRouter, HTTPException, Request, Response
from psycopg.types.json import Jsonb
from PIL import Image, ImageOps, UnidentifiedImageError
from starlette.concurrency import run_in_threadpool

from auth import lookup_user, require_origin
from db import pool
from inventory import INVENTORY_JOIN
from portrait_edit import create_ai_portrait
from shop import FRAME_COLUMNS, PRIMARY_IMAGE, Product
from tryon_images import PORTRAIT_VERSION, PortraitError


router = APIRouter(prefix="/api/profile")
MAX_PHOTO_BYTES = 5 * 1024 * 1024


async def read_upload(request, max_bytes):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > max_bytes:
            raise HTTPException(413, "The upload is too large.")
        data.extend(chunk)
    if not data:
        raise HTTPException(422, "Choose a file before uploading.")
    return bytes(data)


def profile_user(connection, request):
    user = lookup_user(connection, request)
    if not user:
        raise HTTPException(401, "Sign in to use your profile.")
    return user


def recent_products(connection, user_id):
    return connection.execute(f"""
        SELECT {FRAME_COLUMNS}
        FROM product_views v JOIN skus s USING (sku) {INVENTORY_JOIN} {PRIMARY_IMAGE}
        WHERE v.user_id = %s ORDER BY v.viewed_at DESC LIMIT 8
    """, (user_id,)).fetchall()


def shopping_history(connection, user_id):
    purchases = connection.execute("""
        SELECT i.sku, i.quantity, i.unit_price_credits, s.category, s.frame_shape, s.frame_color
        FROM (
            SELECT id, created_at FROM shop_orders
            WHERE user_id = %s ORDER BY created_at DESC LIMIT 3
        ) o JOIN shop_order_items i ON i.order_id = o.id JOIN skus s USING (sku)
        ORDER BY o.created_at DESC, i.sku LIMIT 12
    """, (user_id,)).fetchall()
    return {"recently_viewed": recent_products(connection, user_id), "recent_purchases": purchases}


@router.get("")
def get_profile(request: Request):
    with pool.connection() as connection:
        user_id = profile_user(connection, request)["id"]
        photo = connection.execute("""
            SELECT updated_at, tryon_portrait IS NOT NULL AS portrait_ready,
                   COALESCE(tryon_geometry ->> 'version' = %s, false) AS ai_ready
            FROM profile_photos WHERE user_id = %s
        """, (str(PORTRAIT_VERSION), user_id)).fetchone()
        return {**photo_urls(photo), **shopping_history(connection, user_id)}


@router.get("/photo")
def get_photo(request: Request):
    with pool.connection() as connection:
        user_id = profile_user(connection, request)["id"]
        photo = connection.execute("SELECT photo FROM profile_photos WHERE user_id = %s", (user_id,)).fetchone()
    if not photo:
        raise HTTPException(404, "There is no saved photo.")
    return Response(photo["photo"], media_type="image/jpeg", headers={"X-Content-Type-Options": "nosniff"})

def prepare_photo(source):
    try:
        return create_ai_portrait(source)
    except PortraitError as error:
        raise HTTPException(422, str(error)) from None


def photo_urls(photo):
    revision = photo["updated_at"].timestamp() if photo else None
    return {
        "photo_url": f"/api/profile/photo?v={revision}" if photo else None,
        "portrait_url": f"/api/try-on/portrait?v={revision}" if photo and photo["portrait_ready"] else None,
        "portrait_ai_ready": bool(photo and photo["ai_ready"]),
    }


def lock_photo_change(connection, user_id):
    row = connection.execute("""
        SELECT pg_try_advisory_xact_lock(hashtextextended('try-on-photo:' || %s, 0)) AS acquired
    """, (str(user_id),)).fetchone()
    if not row["acquired"]:
        raise HTTPException(409, "This account already has a portrait edit in progress.")


def saved_photo(connection, user_id):
    return connection.execute("""
        SELECT photo, updated_at, tryon_portrait IS NOT NULL AS portrait_ready,
               COALESCE(tryon_geometry ->> 'version' = %s, false) AS ai_ready
        FROM profile_photos WHERE user_id = %s
    """, (str(PORTRAIT_VERSION), user_id)).fetchone()


def normalize_upload(data):
    try:
        with Image.open(BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as image:
            if image.width * image.height > 25_000_000:
                raise HTTPException(422, "Choose a photo smaller than 25 megapixels.")
            image = ImageOps.exif_transpose(image)
            image.thumbnail((1400, 1400))
            if "A" in image.getbands() or "transparency" in image.info:
                foreground = image.convert("RGBA")
                background = Image.new("RGB", foreground.size, "white")
                background.paste(foreground, mask=foreground.getchannel("A"))
                image = background
            else:
                image = image.convert("RGB")
            output = BytesIO()
            image.save(output, format="JPEG", quality=90)
            return output.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError):
        raise HTTPException(422, "Choose a valid JPEG, PNG, or WebP photo.") from None


def store_photo(request, data):
    source = normalize_upload(data)
    with pool.connection() as connection:
        user_id = profile_user(connection, request)["id"]
        lock_photo_change(connection, user_id)
        current = saved_photo(connection, user_id)
        if current and current["ai_ready"] and bytes(current["photo"]) == source:
            return photo_urls(current)
        portrait, geometry = prepare_photo(source)
        row = connection.execute("""
            INSERT INTO profile_photos (user_id, photo, tryon_portrait, tryon_geometry) VALUES (%s, %s, %s, %s)
            ON CONFLICT (user_id) DO UPDATE SET photo = excluded.photo, tryon_portrait = excluded.tryon_portrait,
                tryon_geometry = excluded.tryon_geometry, updated_at = clock_timestamp()
            RETURNING updated_at
        """, (user_id, source, portrait, Jsonb(geometry))).fetchone()
        return photo_urls({**row, "portrait_ready": True, "ai_ready": True})


@router.put("/photo")
async def upload_photo(request: Request):
    require_origin(request)
    def authorize():
        with pool.connection() as connection:
            profile_user(connection, request)

    await run_in_threadpool(authorize)
    data = await read_upload(request, MAX_PHOTO_BYTES)
    return await run_in_threadpool(store_photo, request, data)


@router.post("/photo/prepare")
def prepare_saved_photo(request: Request):
    require_origin(request)
    with pool.connection() as connection:
        user_id = profile_user(connection, request)["id"]
        lock_photo_change(connection, user_id)
        row = saved_photo(connection, user_id)
        if not row:
            raise HTTPException(404, "Upload a photo for try-on first.")
        if row["ai_ready"]:
            return photo_urls(row)
        portrait, geometry = prepare_photo(bytes(row["photo"]))
        updated = connection.execute("""
            UPDATE profile_photos SET tryon_portrait = %s, tryon_geometry = %s, updated_at = clock_timestamp()
            WHERE user_id = %s RETURNING updated_at
        """, (portrait, Jsonb(geometry), user_id)).fetchone()
        return photo_urls({**updated, "portrait_ready": True, "ai_ready": True})


@router.delete("/photo")
def remove_photo(request: Request):
    require_origin(request)
    with pool.connection() as connection:
        user_id = profile_user(connection, request)["id"]
        lock_photo_change(connection, user_id)
        connection.execute("DELETE FROM profile_photos WHERE user_id = %s", (user_id,))
    return photo_urls(None)


@router.post("/views", status_code=204)
def record_view(request: Request, item: Product):
    require_origin(request)
    with pool.connection() as connection:
        user_id = profile_user(connection, request)["id"]
        connection.execute("""
            INSERT INTO product_views (user_id, sku)
            SELECT %s, sku FROM skus WHERE sku = %s
            ON CONFLICT (user_id, sku) DO UPDATE SET viewed_at = now()
        """, (user_id, item.sku))
    return Response(status_code=204)
