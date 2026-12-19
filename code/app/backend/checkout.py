import hashlib
import json
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field
from uuid import UUID, uuid4

from auth import lookup_user, require_origin
from db import pool
from fulfillment import DeliveryInput, LENSES, LensCode, estimate_delivery
from inventory import lock_inventory, record_sale, require_stock
from shop import Sku, cart_revision, get_cart, invoke, lock_cart, review_checkout as cart_checkout
from shop_contacts import get_contact


router = APIRouter()


Revision = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class PairChoice(BaseModel):
    sku: Sku
    pair_number: int = Field(ge=1, le=10)
    lens_code: LensCode
    prescription_id: UUID | None = None


class CheckoutConfiguration(BaseModel):
    address_id: UUID
    pairs: list[PairChoice] = Field(min_length=1)


class CheckoutQuote(BaseModel):
    revision: Revision
    configuration: CheckoutConfiguration
    checkout_epoch: UUID | None = None


class CheckoutConfirmation(CheckoutQuote):
    request_id: UUID
    quote_revision: Revision


def digest(document):
    return hashlib.sha256(json.dumps(document, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def pair_key(pair):
    return pair.sku, pair.pair_number


def resolve_quote(connection, user, cart, checkout, *, lock=False):
    if not cart["items"] or cart_revision(cart) != checkout.revision:
        raise HTTPException(409, "Your bag changed. Return to your bag to review checkout again.")

    configuration = checkout.configuration
    choices = sorted(configuration.pairs, key=pair_key)
    expected = sorted((line["sku"], number)
                      for line in cart["items"] for number in range(1, line["quantity"] + 1))
    if [pair_key(choice) for choice in choices] != expected:
        raise HTTPException(422, "Choose a lens and prescription option for each pair in your bag.")

    user_id = user["id"]
    address = get_contact(connection, "saved_addresses", user_id, configuration.address_id, lock=lock)
    if address is None:
        raise HTTPException(409, "Choose a saved delivery address that's still in your account.")
    prescriptions = {}
    pairs = []
    preparation_days = 0
    for choice in choices:
        prescription = None
        if choice.prescription_id:
            if choice.prescription_id not in prescriptions:
                prescription = get_contact(connection, "prescription_profiles", user_id, choice.prescription_id, lock=lock)
                if prescription is None:
                    raise HTTPException(409, "Choose a saved prescription that's still in your account.")
                if prescription["pd"] is None and prescription["right_pd"] is None:
                    raise HTTPException(422, f'Add pupillary distance (PD) for {prescription["name"]} before checking out.')
                prescriptions[choice.prescription_id] = prescription
            prescription = prescriptions[choice.prescription_id]
        lens = LENSES[choice.lens_code]
        preparation_days = max(preparation_days, lens["days"] + int(prescription is not None))
        pairs.append({
            "sku": choice.sku, "pair_number": choice.pair_number,
            "lens_code": choice.lens_code, "lens_name": lens["name"], "lens_credits": lens["credits"],
            "prescription": prescription,
        })

    delivery = estimate_delivery(address["pin_code"], preparation_days)
    lens_credits = sum(pair["lens_credits"] for pair in pairs)
    snapshot = {
        "revision": checkout.revision, "delivery": delivery,
        "shipping_address": address, "pairs": pairs, "lens_credits": lens_credits,
        "frame_credits": cart["total_credits"], "total_credits": cart["total_credits"] + lens_credits,
    }
    return {**snapshot, "quote_revision": digest(snapshot)}


def signed_in_user(connection, request):
    user = lookup_user(connection, request)
    if not user:
        raise HTTPException(401, "Sign in to check out.")
    return user


def balance(connection, user_id, *, lock=False):
    query = "SELECT balance_credits FROM credit_wallets WHERE user_id = %s"
    if lock:
        query += " FOR UPDATE"
    wallet = connection.execute(query, (user_id,)).fetchone()
    return wallet["balance_credits"] if wallet else 0


def checkout_epoch(connection, user_id):
    return str(connection.execute(
        "SELECT checkout_epoch FROM users WHERE id = %s", (user_id,),
    ).fetchone()["checkout_epoch"])


def active_review(connection, user_id):
    return connection.execute("""
        SELECT id, cart_revision, configuration, snapshot_hash FROM checkout_reviews
        WHERE user_id = %s AND expires_at > now()
    """, (user_id,)).fetchone()


def payment_quote(quote, review_id, configuration, credit_balance):
    return {
        **quote, "configuration": configuration, "checkout_id": str(review_id),
        "quote_revision": digest([str(review_id), quote["quote_revision"]]),
        "balance_credits": credit_balance,
    }


def prepare_review(connection, user, checkout):
    user_id = user["id"]
    lock_cart(connection, user_id)
    if checkout.checkout_epoch and str(checkout.checkout_epoch) != checkout_epoch(connection, user_id):
        raise HTTPException(409, "Checkout was cancelled. Start again from your bag.")
    cart = get_cart(connection, None, user)
    quote = resolve_quote(connection, user, cart, checkout)
    require_stock(cart["items"])
    current = active_review(connection, user_id)
    configuration = checkout.configuration.model_dump(mode="json")
    if current and current["snapshot_hash"] == quote["quote_revision"]:
        review_id = current["id"]
    else:
        review_id = uuid4()
        connection.execute("""
            INSERT INTO checkout_reviews (user_id, id, cart_revision, configuration, snapshot_hash)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (user_id) DO UPDATE SET
                id = excluded.id, cart_revision = excluded.cart_revision, configuration = excluded.configuration,
                snapshot_hash = excluded.snapshot_hash, expires_at = now() + interval '30 minutes'
        """, (user_id, review_id, checkout.revision, Jsonb(configuration), quote["quote_revision"]))
    return payment_quote(quote, review_id, configuration, balance(connection, user_id))


def cancel_current_checkout(connection, _args, user):
    user_id = user["id"]
    lock_cart(connection, user_id)
    connection.execute("DELETE FROM checkout_reviews WHERE user_id = %s", (user_id,))
    connection.execute("UPDATE users SET checkout_epoch = gen_random_uuid() WHERE id = %s", (user_id,))
    return {"status": "cancelled"}


@router.get("/api/checkout")
def review_checkout(request: Request):
    with pool.connection() as connection:
        user = signed_in_user(connection, request)
        lock_cart(connection, user["id"])
        review = cart_checkout(connection, None, user)
        review["checkout_epoch"] = checkout_epoch(connection, user["id"])
        current = active_review(connection, user["id"])
        if current and current["cart_revision"] == review["revision"]:
            review["configuration"] = current["configuration"]
            try:
                checkout = CheckoutQuote(revision=review["revision"], configuration=current["configuration"])
                quote = resolve_quote(connection, user, review["cart"], checkout)
                require_stock(review["cart"]["items"])
                if current["snapshot_hash"] == quote["quote_revision"]:
                    review["quote"] = payment_quote(quote, current["id"], current["configuration"], review["balance_credits"])
                else:
                    review["review_error"] = "Your order details changed. Review your order again."
            except HTTPException as error:
                review["review_error"] = error.detail
        return review


@router.delete("/api/checkout")
def cancel_checkout(request: Request):
    require_origin(request)
    with pool.connection() as connection:
        return cancel_current_checkout(connection, None, signed_in_user(connection, request))


@router.delete("/api/checkout/quote/{checkout_id}")
def discard_quote(request: Request, checkout_id: UUID):
    require_origin(request)
    with pool.connection() as connection:
        user = signed_in_user(connection, request)
        lock_cart(connection, user["id"])
        connection.execute("DELETE FROM checkout_reviews WHERE user_id = %s AND id = %s", (user["id"], checkout_id))
        return {"checkout_epoch": checkout_epoch(connection, user["id"])}


@router.get("/api/delivery-estimate")
def delivery_estimate(request: Request, options: Annotated[DeliveryInput, Query()]):
    return invoke("get_delivery_estimate", options.model_dump(), request)


@router.post("/api/checkout/quote")
def quote_checkout(request: Request, checkout: CheckoutQuote):
    require_origin(request)
    with pool.connection() as connection:
        return prepare_review(connection, signed_in_user(connection, request), checkout)


@router.post("/api/checkout")
def confirm_checkout(request: Request, confirmation: CheckoutConfirmation):
    require_origin(request)
    with pool.connection() as connection:
        user = signed_in_user(connection, request)
        return place_order(connection, user, confirmation)


def place_order(connection, user, confirmation):
    user_id = user["id"]
    lock_cart(connection, user_id)
    checkout_hash = digest({
        "revision": confirmation.revision,
        "quote_revision": confirmation.quote_revision,
        "address_id": str(confirmation.configuration.address_id),
        "pairs": [choice.model_dump(mode="json") for choice in sorted(confirmation.configuration.pairs, key=pair_key)],
    })
    previous = connection.execute("""
        SELECT id, total_credits, checkout_hash FROM shop_orders
        WHERE user_id = %s AND request_id = %s
    """, (user_id, confirmation.request_id)).fetchone()
    if previous:
        if previous["checkout_hash"] != checkout_hash:
            raise HTTPException(409, "This checkout request was already used for a different order.")
        return {
            "order_id": previous["id"],
            "total_credits": previous["total_credits"],
            "balance_credits": balance(connection, user_id),
            "cart": get_cart(connection, None, user),
        }

    current = active_review(connection, user_id)
    if not current or digest([str(current["id"]), current["snapshot_hash"]]) != confirmation.quote_revision:
        raise HTTPException(409, "This review is no longer current. Open checkout to review your order.")
    cart = get_cart(connection, None, user)
    quote = resolve_quote(connection, user, cart, confirmation, lock=True)
    if quote["quote_revision"] != current["snapshot_hash"]:
        raise HTTPException(409, "Your order details changed. Review your order again.")
    locked = lock_inventory(connection, [item["sku"] for item in cart["items"]])
    require_stock(cart["items"], locked=locked)
    total = quote["total_credits"]
    available = balance(connection, user_id, lock=True)
    if available < total:
        raise HTTPException(409, "You do not have enough app credits for this order.")

    order_id = uuid4()
    connection.execute("""
        INSERT INTO shop_orders (id, user_id, request_id, cart_revision, total_credits,
                                 shipping_address, delivery_earliest, delivery_latest, checkout_hash)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
    """, (order_id, user_id, confirmation.request_id, confirmation.revision, total,
          Jsonb(quote["shipping_address"]), quote["delivery"]["earliest"], quote["delivery"]["latest"], checkout_hash))
    with connection.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO shop_order_items (order_id, sku, quantity, unit_price_credits)
            VALUES (%s, %s, %s, %s)
        """, [(order_id, line["sku"], line["quantity"], line["price_credits"]) for line in cart["items"]])
        cursor.executemany("""
            INSERT INTO shop_order_lenses (order_id, sku, pair_number, lens_code, lens_name, lens_credits, prescription)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, [
            (order_id, pair["sku"], pair["pair_number"], pair["lens_code"], pair["lens_name"], pair["lens_credits"],
             Jsonb(pair["prescription"]) if pair["prescription"] else None)
            for pair in quote["pairs"]
        ])
    record_sale(connection, order_id, cart["items"])
    connection.execute("""
        INSERT INTO credit_transactions (user_id, amount_credits, reference, description)
        VALUES (%s, %s, %s, 'Storefront order')
    """, (user_id, -total, f"order:{order_id}"))
    connection.execute("DELETE FROM cart_items WHERE user_id = %s", (user_id,))
    cancel_current_checkout(connection, None, user)
    return {
        "order_id": order_id,
        "total_credits": total,
        "balance_credits": available - total,
        "cart": get_cart(connection, None, user),
    }


@router.get("/api/orders")
def order_history(request: Request):
    with pool.connection() as connection:
        user = signed_in_user(connection, request)
        orders = connection.execute("""
            WITH recent_orders AS (
                SELECT id AS order_id, total_credits, created_at, delivery_earliest, delivery_latest
                FROM shop_orders WHERE user_id = %s ORDER BY created_at DESC, id DESC LIMIT 20
            )
            SELECT recent.*, preview.item_count, preview.pair_count, preview.items
            FROM recent_orders recent
            CROSS JOIN LATERAL (
                SELECT count(*) AS item_count, coalesce(sum(items.quantity), 0) AS pair_count,
                       coalesce(jsonb_agg(to_jsonb(items) - 'position' ORDER BY items.sku)
                                FILTER (WHERE items.position <= 3), '[]'::jsonb) AS items
                FROM (
                    SELECT s.sku, s.category, s.frame_shape, s.frame_color, line.quantity,
                           '/' || image.path AS image_url,
                           row_number() OVER (ORDER BY s.sku) AS position
                    FROM shop_order_items line JOIN skus s USING (sku)
                    LEFT JOIN images image ON image.sku = s.sku AND image.view_code = 0
                    WHERE line.order_id = recent.order_id
                ) items
            ) preview
            ORDER BY recent.created_at DESC, recent.order_id DESC
        """, (user["id"],)).fetchall()
        return {"orders": orders}


@router.get("/api/orders/{order_id}")
def order_receipt(request: Request, order_id: UUID):
    with pool.connection() as connection:
        user = signed_in_user(connection, request)
        order = connection.execute("""
            SELECT id AS order_id, total_credits, created_at, delivery_earliest, delivery_latest, shipping_address
            FROM shop_orders WHERE id = %s AND user_id = %s
        """, (order_id, user["id"])).fetchone()
        if order is None:
            raise HTTPException(404, "Order not found.")
        order["items"] = connection.execute("""
            SELECT s.sku, s.category, s.frame_shape, s.frame_color, line.quantity,
                   line.unit_price_credits AS price_credits,
                   line.unit_price_credits * line.quantity AS subtotal_credits, '/' || image.path AS image_url
            FROM shop_order_items line JOIN skus s USING (sku)
            LEFT JOIN images image ON image.sku = s.sku AND image.view_code = 0
            WHERE line.order_id = %s ORDER BY s.sku
        """, (order_id,)).fetchall()
        lenses = connection.execute("""
            SELECT sku, pair_number, lens_name, lens_credits, prescription ->> 'name' AS wearer
            FROM shop_order_lenses WHERE order_id = %s ORDER BY pair_number
        """, (order_id,)).fetchall()
    by_sku = {}
    for pair in lenses:
        by_sku.setdefault(pair["sku"], []).append(pair)
    for item in order["items"]:
        item["pairs"] = by_sku.get(item["sku"], [])
        item["subtotal_credits"] += sum(pair["lens_credits"] for pair in item["pairs"])
    return order
