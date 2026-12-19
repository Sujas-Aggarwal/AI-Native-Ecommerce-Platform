from dataclasses import dataclass
from typing import Annotated, Callable, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from auth import digest, lookup_user
from catalog import FRAME_COLUMNS, PRIMARY_IMAGE, recommend_similar, search_products
from db import pool
from fulfillment import DeliveryInput, get_delivery_estimate, lens_options
from inventory import Availability, INVENTORY_JOIN, require_cart_quantity, stock_issues
from tryon_assets import SUNGLASSES_UNAVAILABLE


Sku = Annotated[int, Field(ge=1, le=2_147_483_647)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FrameFilters(Input):
    availability: Availability = Field(
        "all", description="Use in_stock for purchasable frames, out_of_stock for any sold-out frame, or restocking for sold-out frames with an expected restock date."
    )
    frame_color: str | None = Field(None, min_length=1, max_length=30, description="Exact catalog color, for example Black or Transparent")
    frame_thickness: Literal["Thin", "Medium", "Thick", "Oversized"] | None = None
    frame_shape: str | None = Field(None, min_length=1, max_length=30, description="Exact shape, for example Rectangle or Cat Eye")
    exclude_frame_shape: str | None = Field(None, min_length=1, max_length=30, description="Exclude an exact frame shape, for example Cat Eye")
    frame_transparency: Literal["Transparent", "Semi-Transparent", "Opaque"] | None = None
    frame_construction: Literal["Full Rim", "Half Rim", "Rimless"] | None = None


class Search(FrameFilters):
    query: str = Field("", max_length=100, description="Frame style, color, material, or SKU")
    category: Literal["all", "eyeglasses", "sunglasses"] = "all"
    mode: Literal["keyword", "semantic"] = Field("keyword", description="Use semantic mode for natural-language style, occasion, or fit descriptions")
    sort: Literal["featured", "price_asc", "price_desc"] = "featured"
    max_credits: int | None = Field(None, ge=1, le=10_000, description='Maximum price in app credits')
    limit: int = Field(12, ge=1, le=48)
    offset: int = Field(0, ge=0, le=10_000)


class Recommendations(FrameFilters):
    category: Literal["all", "eyeglasses", "sunglasses"] = "all"
    availability: Availability = "in_stock"
    max_credits: int | None = Field(None, ge=1, le=10_000)
    limit: int = Field(8, ge=1, le=12)


class Product(Input):
    sku: Sku


class SimilarOptions(FrameFilters):
    include_variants: bool = Field(False, description="Allow another color or variant from the source product family")
    limit: int = Field(6, ge=1, le=12)
    max_credits: int | None = Field(None, ge=1, le=10_000, description="Maximum price in app credits")


class SimilarFrames(SimilarOptions, Product):
    pass


class Comparison(Input):
    skus: list[Sku] = Field(min_length=1, max_length=4, description="The exact frames to compare, in order. Supply one SKU when using alternative.")
    alternative: SimilarOptions | None = Field(None, description="Find the closest matching alternative for a single reference SKU")


class CartItem(Product):
    quantity: int = Field(ge=0, le=10, description="Desired quantity. Set to zero to remove the item.")


class CartItems(Input):
    items: list[CartItem] = Field(min_length=1, max_length=12)
    expected_revision: str | None = Field(None, min_length=64, max_length=64)


def get_product_details(connection, args, _user):
    item = connection.execute(f"""
        SELECT {FRAME_COLUMNS} FROM skus s {INVENTORY_JOIN} {PRIMARY_IMAGE} WHERE s.sku = %s
    """, (args.sku,)).fetchone()
    if not item:
        raise HTTPException(404, "Frame not found.")
    item["try_on_available"] = item["category"] != "sunglasses" and bool(item["image_url"])
    if item["category"] == "sunglasses":
        item["try_on_unavailable_reason"] = SUNGLASSES_UNAVAILABLE
    item["images"] = connection.execute("""
        SELECT '/' || path AS url, image_type
        FROM images WHERE sku = %s AND image_type IN ('open', 'isometric', 'side', 'close')
        ORDER BY view_code
    """, (args.sku,)).fetchall()
    item["variants"] = connection.execute(f"""
        SELECT {FRAME_COLUMNS} FROM skus s {INVENTORY_JOIN} {PRIMARY_IMAGE} WHERE s.pku = %s ORDER BY s.sku
    """, (item["pku"],)).fetchall()
    return item


def recommendation_history(connection, user_id, category):
    return connection.execute("""
        WITH interactions AS (
            SELECT sku, viewed_at AS happened_at, 1 AS weight
            FROM product_views WHERE user_id = %(user_id)s
            UNION ALL
            SELECT item.sku, orders.created_at, 3
            FROM shop_orders orders JOIN shop_order_items item ON item.order_id = orders.id
            WHERE orders.user_id = %(user_id)s
        ), preferences AS (
            SELECT DISTINCT ON (s.pku) s.sku, s.pku, s.category, s.frame_shape, happened_at, weight
            FROM interactions JOIN skus s USING (sku)
            WHERE (%(category)s = 'all' OR s.category = %(category)s)
            ORDER BY s.pku, weight * exp(-greatest(0, extract(epoch FROM (now() - happened_at))) / 5184000) DESC,
                     happened_at DESC, s.sku
        )
        SELECT sku, pku, category, frame_shape FROM preferences
        ORDER BY weight * exp(-greatest(0, extract(epoch FROM (now() - happened_at))) / 5184000) DESC,
                 happened_at DESC, sku
        LIMIT 16
    """, {"user_id": user_id, "category": category}).fetchall()


def recommend_for_you(connection, args, user):
    history = recommendation_history(connection, user["id"], args.category) if user else []
    filters = args.model_dump(exclude={"category", "limit"})
    seen = {row["pku"] for row in history}
    source_styles = {}
    for frame in history:
        source_styles.setdefault((frame["category"], frame["frame_shape"]), frame)

    queues = []
    for anchor in list(source_styles.values())[:4]:
        result = recommend_similar(connection, SimilarFrames(sku=anchor["sku"], limit=12, **filters), user)
        queues.append(iter(result["items"]))

    items = []
    while queues and len(items) < args.limit:
        remaining = []
        for queue in queues:
            match = next((frame for frame in queue if frame["pku"] not in seen), None)
            if match is None:
                continue
            items.append({**match, "recommendation_source": "shopping_history"})
            seen.add(match["pku"])
            remaining.append(queue)
            if len(items) == args.limit:
                break
        queues = remaining

    personalized_count = len(items)
    if personalized_count < args.limit:
        starters = search_products(connection, Search(category=args.category, limit=48, **filters), user)
        items.extend(
            {**frame, "recommendation_source": "catalog"}
            for frame in starters["items"] if frame["pku"] not in seen
        )
    return {"items": items[:args.limit], "personalized_count": personalized_count}


def compare_products(connection, args, user):
    skus = list(dict.fromkeys(args.skus))
    if args.alternative:
        if len(args.skus) != 1:
            raise HTTPException(422, "Choose one reference frame when searching for an alternative.")
        filters = {**args.alternative.model_dump(), "sku": skus[0], "limit": 1}
        matches = recommend_similar(connection, SimilarFrames(**filters), user)["items"]
        if not matches:
            raise HTTPException(404, "No similar frame matched those filters. Try changing the filters.")
        skus.append(matches[0]["sku"])
    if len(skus) < 2:
        raise HTTPException(422, "Choose at least two different frames.")
    return {"items": [get_product_details(connection, Product(sku=sku), user) for sku in skus]}


def get_cart(connection, _args, user):
    items = connection.execute(f"""
        SELECT {FRAME_COLUMNS}, c.quantity, s.price_credits * c.quantity AS subtotal_credits,
               c.quantity > stock.stock_quantity AS stock_issue
        FROM cart_items c JOIN skus s USING (sku) {INVENTORY_JOIN} {PRIMARY_IMAGE}
        WHERE c.user_id = %s ORDER BY s.sku
    """, (user["id"],)).fetchall()
    return {
        "items": items,
        "quantity": sum(item["quantity"] for item in items),
        "total_credits": sum(item["subtotal_credits"] for item in items),
    }


def lock_cart(connection, user_id):
    connection.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (user_id,))


def change_cart_item(connection, args, user):
    if args.quantity:
        require_cart_quantity(connection, args.sku, args.quantity)
        connection.execute("""
            INSERT INTO cart_items (user_id, sku, quantity) VALUES (%s, %s, %s)
            ON CONFLICT (user_id, sku) DO UPDATE SET quantity = excluded.quantity
        """, (user["id"], args.sku, args.quantity))
    else:
        connection.execute("DELETE FROM cart_items WHERE user_id = %s AND sku = %s", (user["id"], args.sku))


def set_cart_items(connection, args, user):
    if len({item.sku for item in args.items}) != len(args.items):
        raise HTTPException(422, "Give one quantity per frame.")
    lock_cart(connection, user["id"])
    before = cart_revision(get_cart(connection, None, user))
    if args.expected_revision and before != args.expected_revision:
        raise HTTPException(409, "Your bag changed. Review it before confirming the update.")
    for item in args.items:
        change_cart_item(connection, item, user)
    cart = get_cart(connection, args, user)
    if cart_revision(cart) != before:
        connection.execute("DELETE FROM checkout_reviews WHERE user_id = %s", (user["id"],))
    return cart


def set_cart_item(connection, args, user):
    return set_cart_items(connection, CartItems(items=[args]), user)


def get_wallet(connection, _args, user):
    wallet = connection.execute("SELECT balance_credits FROM credit_wallets WHERE user_id = %s", (user["id"],)).fetchone()
    return wallet or {"balance_credits": 0}


def cart_revision(cart):
    return digest("|".join(
        f"{item['sku']}:{item['quantity']}:{item['price_credits']}" for item in cart["items"]
    ))


def review_checkout(connection, _args, user):
    cart = get_cart(connection, None, user)
    if not cart["items"]:
        raise HTTPException(409, "Add a frame to your bag before checking out.")
    return {
        "cart": cart, "revision": cart_revision(cart),
        **get_wallet(connection, None, user), "lens_options": lens_options(),
        "stock_issues": stock_issues(cart["items"]),
    }


@dataclass(frozen=True)
class Tool:
    description: str
    input: type[Input]
    action: Callable
    account: bool = False
    read_only: bool = True
    optional_account: bool = False

    def schema(self, name):
        return {
            "name": name, "description": self.description, "inputSchema": self.input.model_json_schema(),
            "annotations": {"readOnlyHint": self.read_only, "idempotentHint": True},
        }


TOOLS = {
    "search_products": Tool("Find glasses by keyword, SKU, or style description and filter by availability.", Search, search_products),
    "recommend_for_you": Tool("Recommend frames using the shopper’s browsing and purchases. Use this for personal suggestions or picks for me. Browse catalog picks when history is unavailable.", Recommendations, recommend_for_you, optional_account=True),
    "recommend_similar": Tool("Find similar frames for a known SKU, with exact color, shape, and thickness filters.", SimilarFrames, recommend_similar),
    "get_product_details": Tool("Show a frame, its photos, price, stock, estimated restock date, and variants.", Product, get_product_details),
    "compare_products": Tool("Compare exact SKUs, or supply one SKU and find an alternative matching the exact filters.", Comparison, compare_products),
    "get_cart": Tool("Read the signed-in shopper’s bag and credit total.", Input, get_cart, account=True),
    "set_cart_item": Tool("Set the quantity of a frame in the signed-in shopper’s bag.", CartItem, set_cart_item, account=True, read_only=False),
    "set_cart_items": Tool("Set the bag quantities for several exact SKUs together. Existing items outside the selection stay in the bag.", CartItems, set_cart_items, account=True, read_only=False),
    "get_delivery_estimate": Tool("Estimate delivery from an Indian PIN code and lens type. This is not carrier tracking.", DeliveryInput, get_delivery_estimate),
    "review_checkout": Tool("Review the bag, total and credit balance before the shopper confirms checkout.", Input, review_checkout, account=True),
    "get_wallet": Tool("Read the signed-in shopper’s app credit balance.", Input, get_wallet, account=True),
}


def invoke(name, payload, request, credential_kind="session"):
    tool = TOOLS.get(name)
    if not tool:
        raise HTTPException(404, "Shopping tool not found.")
    return invoke_tool(tool, payload, request, credential_kind)


def invoke_tool(tool, payload, request, credential_kind):
    try:
        args = tool.input.model_validate(payload)
    except ValidationError as error:
        details = [
            f"{'.'.join(map(str, detail['loc'])) or 'input'}: {detail['msg']}"
            for detail in error.errors()
        ]
        raise HTTPException(422, "; ".join(details)) from None
    with pool.connection() as connection:
        user = lookup_user(connection, request, credential_kind) if tool.account or tool.optional_account else None
        if tool.account and not user:
            raise HTTPException(401, "Sign in to use this shopping tool.")
        return tool.action(connection, args, user)
