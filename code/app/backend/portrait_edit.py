"""Generate the reusable try-on headshot from the shopper's photo."""

import base64
import binascii
import logging
import os
from io import BytesIO
from threading import BoundedSemaphore

import httpx
from fastapi import HTTPException
from PIL import Image, UnidentifiedImageError

from tryon_images import analyze_face, prepare_portrait

log = logging.getLogger(__name__)
EDIT_URL = "https://api.openai.com/v1/images/edits"
EDIT_SLOTS = BoundedSemaphore(2)
HEADSHOT_PROMPT = """
Edit the attached photograph into one tightly controlled studio reference portrait of the same person, for a glasses try-on.
Preserve their identity, age, facial proportions, eye shape and spacing, natural asymmetries, hair, skin tone,
and visible marks. Keep natural skin texture. Change the viewpoint and lighting while preserving the person's appearance.

Square head-and-shoulders photograph, camera directly in front at eye level, face centered, head upright and fully
front-facing. Zero head turn, tilt, or sideways lean. They look straight into the lens. Both eyes, eyebrows, nose bridge,
and both face contours are clearly visible and unobstructed. Remove any glasses from the reference. Keep the entire head and both shoulders inside the frame, with the top 8–12% of the image left as clean backdrop above the hair.
Center the eyes slightly above the middle. Frame it as a head-and-shoulders photograph, with room on both sides of the head.
Use professional portrait lighting: a large softbox close to camera axis, soft fill from the other side, and gentle separation from the backdrop.
Avoid blown highlights, crushed shadows, color casts, bright rims, or heavy retouching. Use a relaxed closed-mouth expression with a natural slight smile.
Use a pure white seamless studio background, evenly lit from edge to edge, with no gradient or visible horizon. Keep the lighting on the face soft and directional, with gentle shadow falloff.
Keep hair and clothing edges natural. Do not retouch, smooth, reshape, lighten skin, add makeup, or add accessories.
Return only the single realistic portrait. No glasses, text, collage, borders, or stylized effects.
""".strip()


def create_ai_portrait(source):
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key:
        raise HTTPException(503, "AI portrait editing requires the storefront’s OpenAI API key.")
    if not EDIT_SLOTS.acquire(blocking=False):
        raise HTTPException(503, "The portrait editor is busy. Try again shortly.")
    try:
        with Image.open(BytesIO(source)) as original:
            # Reject missing or unusably small faces before spending a generation.
            analyze_face(original.convert("RGB"))
        model = os.getenv("OPENAI_PORTRAIT_MODEL", "gpt-image-2.6-flare")
        response = httpx.post(
            EDIT_URL,
            headers={"Authorization": f"Bearer {key}"},
            data={
                "model": model, "prompt": HEADSHOT_PROMPT, "n": "1", "size": "1024x1024",
                "quality": "medium", "background": "opaque", "output_format": "jpeg",
            },
            files={"image[]": ("portrait.jpg", source, "image/jpeg")},
            timeout=httpx.Timeout(120.0, connect=10.0),
        )
        response.raise_for_status()
        try:
            edited = base64.b64decode(response.json()["data"][0]["b64_json"], validate=True)
        except (ValueError, KeyError, IndexError, TypeError, binascii.Error):
            raise HTTPException(502, "The AI portrait editor returned an unusable image.") from None
        with Image.open(BytesIO(edited)) as image:
            return prepare_portrait(image.convert("RGB"))
    except httpx.HTTPStatusError as error:
        status = error.response.status_code
        log.warning("Portrait edit rejected with status %s (request %s)", status, error.response.headers.get("x-request-id"))
        if status in (401, 403, 404):
            raise HTTPException(503, "The storefront’s OpenAI account cannot access the portrait editor.") from None
        if status == 429:
            raise HTTPException(503, "The AI portrait editor reached its quota or rate limit. Try again later.") from None
        if status in (400, 422):
            raise HTTPException(422, "The AI portrait editor could not use this photo. Try a different photo.") from None
        raise HTTPException(502, "The AI portrait editor is unavailable. Try again later.") from None
    except httpx.HTTPError:
        raise HTTPException(503, "The AI portrait editor did not respond. Try again later.") from None
    except (UnidentifiedImageError, OSError):
        raise HTTPException(502, "The AI portrait editor returned an unusable image.") from None
    finally:
        EDIT_SLOTS.release()
