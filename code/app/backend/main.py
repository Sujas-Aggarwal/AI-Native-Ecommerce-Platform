from contextlib import asynccontextmanager
from base64 import b64encode
from dataclasses import replace
from functools import partial
from io import BytesIO
import json
import logging
import os
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.lowlevel.helper_types import ReadResourceContents
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from PIL import Image, ImageOps
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route
from starlette.staticfiles import StaticFiles

from agent_actions import AGENT_TOOLS, router as actions_router
from assistant import router as assistant_router
from shop_profile import router as profile_router
from auth import ORIGIN, lookup_user, require_origin, router as auth_router
from checkout import router as checkout_router
from shop_contacts import router as contacts_router
from tryon import TRYON_TOOLS, router as tryon_router, try_on_frames
from db import initialize, pool
from inventory import router as inventory_router
from mcp_auth import authorization_required, has_mcp_credential, router as mcp_auth_router
from shop import Comparison, Input, Product, Recommendations, Search, SimilarOptions, Sku, TOOLS, get_product_details, invoke, invoke_tool
from pydantic import BaseModel, Field, ValidationError


TOOLS.update(AGENT_TOOLS)
TOOLS.update(TRYON_TOOLS)

log = logging.getLogger(__name__)
image_dir = Path(os.getenv("CATALOG_IMAGES", "/catalog-images")).resolve()
CATALOG_WIDGET_URI = "ui://lenskart/catalog-photos-v1.html"
TRYON_WIDGET_URI = "ui://lenskart/try-on-v1.html"
CATALOG_WIDGET_TYPE = "text/html;profile=mcp-app"
CATALOG_WIDGET = Path(__file__).with_name("catalog_photos.html")
CATALOG_PHOTO_TOOL = "show_catalog_photos"
MCP_TRYON_TOOL = replace(
    TRYON_TOOLS["try_on_frames"],
    action=partial(try_on_frames, include_previews=True),
    description="Show one to four private inline eyeglass previews using the shopper’s prepared portrait. Call this after finding the requested SKUs when the shopper asks for try-on. Read its portrait status before suggesting setup. The gallery displays any rendered previews.",
)
CATALOG_GALLERY_TOOLS = {
    "search_products", "recommend_similar", "recommend_for_you", "compare_products", "get_product_details",
}
CATALOG_GALLERY_LIMIT = 6
CATALOG_PHOTO_GUIDANCE = (
    "Use the Lenskart gallery as the only photo display. In the final answer, omit Markdown or HTML images "
    "and omit photo columns. Use text for the recommendation or comparison, with ordinary product-page "
    "links as a fallback when the gallery is unavailable."
)
mcp = Server("Lenskart", instructions=(
    "Show catalog photos whenever you present specific frames to the shopper, including follow-up requests "
    "for a different color, similar frames, or a comparison. Catalog tools show a gallery for the first six "
    "results. If you present a different subset, a variant from product details, or frames from a previous "
    "turn, call show_catalog_photos with the exact SKUs you are presenting. "
    "For every virtual try-on request, call try_on_frames with the selected SKUs after catalog search. "
    "Ask for portrait setup only when that tool reports it is needed. Let its gallery display the private previews. "
    + CATALOG_PHOTO_GUIDANCE
))
mcp_transport = StreamableHTTPSessionManager(
    mcp, json_response=True, stateless=True,
    security_settings=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[urlsplit(ORIGIN).netloc, "localhost:*", "127.0.0.1:*"],
        allowed_origins=[ORIGIN],
    ),
)


class CatalogPhotos(Input):
    skus: list[Sku] = Field(min_length=1, max_length=CATALOG_GALLERY_LIMIT)


@mcp.list_tools()
async def mcp_tools():
    tools = []
    for name, tool in TOOLS.items():
        if name == "try_on_frames":
            schema = MCP_TRYON_TOOL.schema(name)
            schema["_meta"] = {"ui": {"resourceUri": TRYON_WIDGET_URI}}
            tools.append(types.Tool(**schema))
            continue
        schema = tool.schema(name)
        if name in CATALOG_GALLERY_TOOLS:
            schema["_meta"] = {"ui": {"resourceUri": CATALOG_WIDGET_URI}}
            schema["description"] += " The gallery displays the photos. Keep the written answer text-only."
        tools.append(types.Tool(**schema))
    return tools + [types.Tool(
        name=CATALOG_PHOTO_TOOL,
        description=(
            "Show the exact selected frames as inline photos. Call this when presenting a different subset, "
            "a different color variant, or frames from an earlier turn. Use the SKUs in the order you present them. "
            "The gallery displays the photos. Keep the written answer text-only."
        ),
        inputSchema=CatalogPhotos.model_json_schema(),
        annotations=types.ToolAnnotations(readOnlyHint=True, idempotentHint=True),
        _meta={"ui": {"resourceUri": CATALOG_WIDGET_URI}},
    )]


@mcp.list_resources()
async def mcp_resources():
    return [
        types.Resource(name="Lenskart catalog photos", uri=CATALOG_WIDGET_URI, mimeType=CATALOG_WIDGET_TYPE),
        types.Resource(name="Lenskart virtual try-on", uri=TRYON_WIDGET_URI, mimeType=CATALOG_WIDGET_TYPE),
    ]


@mcp.read_resource()
async def mcp_read_resource(uri):
    if str(uri) not in {CATALOG_WIDGET_URI, TRYON_WIDGET_URI}:
        raise ValueError("Unknown resource.")
    html = await run_in_threadpool(CATALOG_WIDGET.read_text, encoding="utf-8")
    return [ReadResourceContents(content=html, mime_type=CATALOG_WIDGET_TYPE)]


@mcp.call_tool(validate_input=False)
async def mcp_call(name, arguments):
    try:
        return await run_in_threadpool(invoke_mcp, name, arguments, mcp.request_context.request)
    except HTTPException as error:
        return types.CallToolResult(
            isError=True, content=[types.TextContent(type="text", text=str(error.detail))],
        )
    except Exception:
        log.exception("Shopping tool failed: %s", name)
        return types.CallToolResult(
            isError=True, content=[types.TextContent(type="text", text="Shopping tool temporarily unavailable.")],
        )


def invoke_mcp(name, arguments, request):
    if name == CATALOG_PHOTO_TOOL:
        return show_catalog_photos(arguments)
    if name == "try_on_frames":
        return try_on_gallery(arguments, request)
    result = invoke(name, arguments, request, "mcp")
    if name == "get_product_details":
        return catalog_gallery(result, [result], include_image_content=True)
    if name in CATALOG_GALLERY_TOOLS:
        return catalog_gallery(result, result["items"])
    return mcp_product_links(result)


def show_catalog_photos(arguments):
    try:
        selection = CatalogPhotos.model_validate(arguments)
    except ValidationError as error:
        raise HTTPException(422, "Choose one to six valid frame SKUs.") from error

    items = []
    with pool.connection() as connection:
        for sku in dict.fromkeys(selection.skus):
            frame = get_product_details(connection, Product(sku=sku), None)
            items.append({key: frame[key] for key in ("sku", "frame_color", "frame_shape", "price_credits", "image_url")})
    return catalog_gallery({"items": items}, items)


def try_on_gallery(arguments, request):
    result, previews = invoke_tool(MCP_TRYON_TOOL, arguments, request, "mcp")
    details = mcp_product_links(result)
    photos = {}
    for item in details["items"]:
        sku = item["sku"]
        if sku in previews:
            photos[str(sku)] = jpeg_data(BytesIO(previews[sku]))
        item["preview_ready"] = str(sku) in photos
    if photos:
        details.pop("try_on_url")
        guidance = "The private gallery already displays the frames marked preview_ready. Refer to those inline previews in the written answer."
    elif not details["portrait_ready"]:
        details["portrait_setup_url"] = f"{ORIGIN}/account"
        if details["needs_photo_preparation"]:
            guidance = "This connected account has a saved photo. Choose Prepare saved photo with AI in Lenskart to use it for try-on. If a portrait is already prepared under another account, reconnect MCP and choose that Google account."
        else:
            guidance = "This connected account has no saved photo. If a portrait is already prepared under another account, reconnect MCP and choose that Google account. Otherwise, set up a portrait in Lenskart."
    else:
        guidance = "A portrait is ready, but these frames could not be rendered. Explain the item-specific reasons and offer another frame."
    content = [types.TextContent(type="text", text=json.dumps(details, indent=2)),
               types.TextContent(type="text", text=guidance)]
    return types.CallToolResult(content=content, structuredContent=details, _meta={"tryOnPhotos": photos})


def catalog_gallery(result, items, *, include_image_content=False):
    details = mcp_product_links(result)
    content = [types.TextContent(type="text", text=json.dumps(details, indent=2))]
    photos = {}
    for item in items[:CATALOG_GALLERY_LIMIT]:
        if photo := catalog_photo(item["image_url"]):
            photos[str(item["sku"])] = photo
            if include_image_content:
                content.append(types.ImageContent(type="image", data=photo, mimeType="image/jpeg"))
    content.append(types.TextContent(type="text", text=CATALOG_PHOTO_GUIDANCE))
    return types.CallToolResult(content=content, structuredContent=details, _meta={"catalogPhotos": photos})


def mcp_product_links(value):
    if isinstance(value, list):
        return [mcp_product_links(item) for item in value]
    if isinstance(value, dict):
        if "sku" in value and "image_url" in value:
            frame = {key: item for key, item in value.items() if key not in {"image_url", "images"}}
            frame["product_url"] = f"{ORIGIN}/products/{value['sku']}"
            value = frame
        return {key: mcp_product_links(item) for key, item in value.items()}
    return value


def catalog_photo(url):
    if not url or not url.startswith("/images/"):
        return None
    try:
        path = (image_dir / url.removeprefix("/images/")).resolve()
        if not path.is_relative_to(image_dir):
            return None
        return jpeg_data(path)
    except (OSError, Image.DecompressionBombError):
        log.warning("Could not load catalog photo %s", url)
        return None


def jpeg_data(source):
    with Image.open(source) as image:
        photo = ImageOps.exif_transpose(image).convert("RGB")
        photo.thumbnail((768, 768), Image.Resampling.LANCZOS)
        output = BytesIO()
        photo.save(output, format="JPEG", quality=85)
    return b64encode(output.getvalue()).decode("ascii")


@asynccontextmanager
async def lifespan(_app):
    await run_in_threadpool(pool.open, wait=True)
    try:
        await run_in_threadpool(initialize)
        async with mcp_transport.run():
            yield
    finally:
        await run_in_threadpool(pool.close)


app = FastAPI(title="Lenskart Storefront", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
app.include_router(auth_router)
app.include_router(mcp_auth_router)
app.include_router(checkout_router)
app.include_router(profile_router)
app.include_router(contacts_router)
app.include_router(tryon_router)
app.include_router(assistant_router)
app.include_router(actions_router)
app.include_router(inventory_router)


@app.middleware("http")
async def private_responses(request, call_next):
    response = await mcp_auth_challenge(request) if request.url.path == "/mcp" else None
    if response is None:
        response = await call_next(request)
    if request.url.path.startswith(("/api/", "/mcp", "/auth/")) or request.url.path == "/callback":
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response


async def mcp_auth_challenge(request):
    if "authorization" in request.headers:
        if not await run_in_threadpool(has_mcp_credential, request):
            return authorization_required(invalid_token=True)
    elif (request.method == "POST"
            and request.headers.get("content-type", "").split(";", 1)[0].strip().lower() == "application/json"):
        try:
            message = await request.json()
        except ValueError:
            return None  # The MCP transport handles malformed JSON.
        if isinstance(message, dict) and message.get("method") == "tools/call":
            params = message.get("params")
            name = params.get("name") if isinstance(params, dict) else None
            tool = TOOLS.get(name) if isinstance(name, str) else None
            if tool and tool.account:
                return authorization_required(invalid_token=False)
    return None


@app.get("/api/health")
def health():
    with pool.connection() as connection:
        if not connection.execute("SELECT 1 FROM shop_bootstrap WHERE name = 'initial_seed'").fetchone():
            raise HTTPException(503, "Catalog seeding is pending.")
    return {"status": "ok"}


@app.get("/api/products")
def products(request: Request, filters: Annotated[Search, Query()]):
    return invoke("search_products", filters.model_dump(), request)


@app.get("/api/recommendations")
def recommendations(request: Request, options: Annotated[Recommendations, Query()]):
    return invoke("recommend_for_you", options.model_dump(), request)


@app.get("/api/products/{sku}")
def product(request: Request, sku: int):
    return invoke("get_product_details", {"sku": sku}, request)


@app.get("/api/products/{sku}/similar")
def similar_products(request: Request, sku: int, filters: Annotated[SimilarOptions, Query()]):
    return invoke("recommend_similar", {"sku": sku, **filters.model_dump()}, request)


@app.post("/api/compare")
def compare(request: Request, comparison: Comparison):
    return invoke("compare_products", comparison.model_dump(), request)


@app.get("/api/cart")
def cart(request: Request):
    return invoke("get_cart", {}, request)


class CartQuantity(BaseModel):
    quantity: int = Field(ge=0, le=10)


@app.put("/api/cart/{sku}")
def update_cart(request: Request, sku: int, item: CartQuantity):
    require_origin(request)
    return invoke("set_cart_item", {"sku": sku, "quantity": item.quantity}, request)


@app.get("/api/wallet")
def wallet(request: Request):
    return invoke("get_wallet", {}, request)


@app.get("/api/tools")
def browser_tools(request: Request):
    with pool.connection() as connection:
        signed_in = lookup_user(connection, request) is not None
    return {"tools": [
        tool.schema(name) for name, tool in TOOLS.items() if not tool.account or signed_in
    ]}


@app.post("/api/tools/{name}")
def browser_call(request: Request, name: str, arguments: dict):
    tool = TOOLS.get(name)
    if tool and not tool.read_only:
        require_origin(request)
    return invoke(name, arguments, request)


class McpApp:
    async def __call__(self, scope, receive, send):
        await mcp_transport.handle_request(scope, receive, send)


# Use an exact route so MCP clients can POST directly to /mcp without a redirect.
app.router.routes.append(Route("/mcp", McpApp(), methods=["GET", "POST", "DELETE"]))

frontend_dir = Path(os.getenv("FRONTEND_DIST", "/site"))
if image_dir.is_dir():
    app.mount("/images", StaticFiles(directory=image_dir), name="catalog-images")
if (frontend_dir / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=frontend_dir / "assets"), name="frontend-assets")


@app.get("/", include_in_schema=False)
@app.get("/shop", include_in_schema=False)
@app.get("/for-you", include_in_schema=False)
@app.get("/try-on", include_in_schema=False)
@app.get("/products/{sku:int}", include_in_schema=False)
@app.get("/products/{sku:int}/similar", include_in_schema=False)
@app.get("/compare", include_in_schema=False)
@app.get("/bag", include_in_schema=False)
@app.get("/checkout", include_in_schema=False)
@app.get("/orders/{order_id:uuid}", include_in_schema=False)
@app.get("/account", include_in_schema=False)
@app.get("/agent-shopping", include_in_schema=False)
@app.get("/inventory", include_in_schema=False)
@app.get("/review/{action_id:uuid}", include_in_schema=False)
def index():
    if (frontend_dir / "index.html").is_file():
        return FileResponse(frontend_dir / "index.html")
    return JSONResponse({"docs": "/api/docs", "mcp": "/mcp"})
