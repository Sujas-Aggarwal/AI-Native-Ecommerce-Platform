from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from psycopg.types.json import Jsonb
from pydantic import Field, FiniteFloat, StringConstraints, ValidationError

from auth import ORIGIN, require_origin
from checkout import CheckoutConfiguration, CheckoutQuote, PairChoice, balance, cancel_current_checkout, digest, prepare_review
from db import pool
from fulfillment import LENSES, LensCode, lens_options
from inventory import require_cart_quantity, stock_issues
from shop import Input, Product, Tool, cart_revision, get_cart, get_product_details, lock_cart
from shop_contacts import Address, Prescription, get_contact, indian_region, list_contacts, write_contact
from shop_profile import profile_user


router = APIRouter(prefix="/api/shopping-actions")
DraftText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=180)]
DraftNumber = DraftText | FiniteFloat
CONTACTS = {
    "address": ("saved_addresses", Address),
    "prescription": ("prescription_profiles", Prescription),
}


class AddressDraft(Input):
    action_id: UUID | None = Field(None, description="Active address form to fill in. Omit to continue the current form.")
    address_id: UUID | None = Field(None, description="Saved address to edit. The changes take effect when the shopper saves the review.")
    start_new: bool = Field(False, description="Start a new address form, replacing any unfinished address form.")
    replace_fields: list[Literal["label", "recipient", "phone", "line1", "line2", "city", "state", "pin_code"]] = Field(
        default_factory=list, max_length=8, description="Only fields the shopper explicitly asked to correct. Omitted fields retain their values.",
    )
    label: DraftText | None = None
    recipient: DraftText | None = None
    phone: DraftText | None = None
    line1: DraftText | None = Field(None, description="Street address, including house, building or road name.")
    line2: DraftText | None = Field(None, description="Optional apartment or landmark. Explicitly replace with an empty string to clear it.")
    city: DraftText | None = None
    state: DraftText | None = Field(None, description="Indian state or union territory, such as Karnataka or Delhi.")
    pin_code: DraftText | None = None


class EyeDraft(Input):
    sphere: DraftNumber | None = None
    cylinder: DraftNumber | None = None
    axis: DraftNumber | None = None
    add: DraftNumber | None = None


class PrescriptionDraft(Input):
    name: DraftText | None = None
    right: EyeDraft | None = None
    left: EyeDraft | None = None
    pd: DraftNumber | None = None
    right_pd: DraftNumber | None = None
    left_pd: DraftNumber | None = None


class ExplicitPair(PairChoice):
    prescription_id: UUID | None = Field(description="The chosen wearer prescription ID, or null if the shopper chose no prescription.")


class AgentCheckout(CheckoutConfiguration):
    pairs: list[ExplicitPair] = Field(min_length=1)
    checkout_epoch: UUID | None = None


class FramePurchase(Product):
    address_id: UUID
    lens_code: LensCode = "standard"
    prescription_id: UUID | None = Field(description="Chosen wearer ID, or null when the shopper selected non-prescription.")
    quantity: int = Field(1, ge=1, le=10)
    max_credits: int | None = Field(None, ge=1, description="The shopper's ceiling for this purchase, including lenses.")


class ActionId(Input):
    action_id: UUID


def public_action(row):
    result = {
        "action_id": str(row["id"]), "kind": row["kind"], "status": row["status"],
        "review_url": f"{ORIGIN}/review/{row['id']}",
    }
    if row["status"] == "completed":
        result.update(row["result"])
    return result


def recent_actions(connection, user_id):
    rows = connection.execute("""
        SELECT id, kind, status, result FROM shopping_actions
        WHERE user_id = %s AND kind <> 'checkout' AND expires_at > now() ORDER BY created_at DESC LIMIT 5
    """, (user_id,)).fetchall()
    return [public_action(row) for row in rows]


def load_action(connection, user_id, action_id, *, lock=False):
    query = """SELECT id, kind, status, draft, result, expires_at > now() AS active
               FROM shopping_actions WHERE id = %s AND user_id = %s"""
    if lock:
        query += " FOR UPDATE"
    row = connection.execute(query, (action_id, user_id)).fetchone()
    if not row:
        raise HTTPException(404, "Shopping review not found.")
    if not row["active"]:
        raise HTTPException(410, "This shopping review expired. Ask the agent to prepare it again.")
    return row


def create_action(connection, user_id, kind, draft):
    lock_cart(connection, user_id)
    connection.execute("""
        DELETE FROM shopping_actions WHERE id IN (
            SELECT id FROM shopping_actions WHERE expires_at <= now() FOR UPDATE SKIP LOCKED
        )
    """)
    draft_key = digest(draft)
    existing = connection.execute("""
        SELECT id, kind, status, result FROM shopping_actions
        WHERE user_id = %s AND kind = %s AND draft_key = %s AND status = 'pending' AND expires_at > now()
        ORDER BY created_at DESC LIMIT 1
    """, (user_id, kind, draft_key)).fetchone()
    if existing:
        return public_action(existing)
    connection.execute("""
        UPDATE shopping_actions SET status = 'cancelled', draft = NULL, draft_key = ''
        WHERE user_id = %s AND kind = %s AND status = 'pending'
    """, (user_id, kind))
    row = connection.execute("""
        INSERT INTO shopping_actions (id, user_id, kind, draft, draft_key)
        VALUES (%s, %s, %s, %s, %s) RETURNING id, kind, status
    """, (uuid4(), user_id, kind, Jsonb(draft), draft_key)).fetchone()
    return public_action(row)


def pending_address(connection, user_id):
    return connection.execute("""
        SELECT id, draft FROM shopping_actions WHERE user_id = %s AND kind = 'address'
          AND status = 'pending' AND expires_at > now()
    """, (user_id,)).fetchone()


def draft_address(connection, args, user):
    replacements = set(args.replace_fields)
    supplied = {
        key: value for key, value in args.model_dump(
            exclude={"action_id", "address_id", "start_new", "replace_fields"}, exclude_none=True,
        ).items() if value or (key == "line2" and key in replacements)
    }
    if "state" in supplied:
        try:
            supplied["state"] = indian_region(supplied["state"])
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
    user_id = user["id"]
    lock_cart(connection, user_id)
    action_id = args.action_id
    if sum((args.start_new, action_id is not None, args.address_id is not None)) > 1:
        raise HTTPException(422, "Choose one address to edit or start a separate address.")
    active = pending_address(connection, user_id)
    if args.address_id:
        if active and active["draft"].get("_address_id") == str(args.address_id):
            action_id = active["id"]
        else:
            current = get_contact(connection, "saved_addresses", user_id, args.address_id, lock=True)
            if current is None:
                raise HTTPException(404, "Saved address not found.")
            current.pop("id")
            draft = {**current, **{key: value for key, value in supplied.items() if key in replacements or not current.get(key)},
                     "_address_id": str(args.address_id), "_original_hash": digest(current)}
            action = create_action(connection, user_id, "address", draft)
            return address_review_result(action, current, draft, supplied)
    elif action_id is None and not args.start_new:
        if active:
            action_id = active["id"]
    if action_id is None:
        action = create_action(connection, user_id, "address", supplied)
        return {**action, "missing_fields": missing_address_fields(supplied)}

    row = load_action(connection, user_id, action_id, lock=True)
    if row["kind"] != "address" or row["status"] != "pending":
        raise HTTPException(409, "Choose a pending delivery address review to add details.")
    draft = row["draft"]
    changes = {key: value for key, value in supplied.items() if key in replacements or not draft.get(key)}
    updated = {**draft, **changes}
    if updated != draft:
        updated["_corrected_fields"] = [
            key for key in changes if key in replacements and changes[key] != draft.get(key)
        ]
        connection.execute("""
            UPDATE shopping_actions SET draft = %s, draft_key = %s WHERE id = %s
        """, (Jsonb(updated), digest(updated), action_id))
    return address_review_result(public_action(row), draft, updated, supplied)


def address_review_result(action, previous, draft, supplied):
    return {
        **action, "missing_fields": missing_address_fields(draft),
        "updated_fields": [key for key in supplied if previous.get(key) != draft.get(key)],
        "preserved_fields": [key for key, value in supplied.items() if draft.get(key) != value],
    }


def missing_address_fields(draft):
    return [key for key, field in Address.model_fields.items() if field.is_required() and not draft.get(key)]


def draft_prescription(connection, args, user):
    return create_action(connection, user["id"], "prescription", args.model_dump(mode="json", exclude_none=True))


def checkout_options(connection, args, user):
    cart = get_cart(connection, args, user)
    addresses = list_contacts(connection, "saved_addresses", user["id"])
    prescriptions = list_contacts(connection, "prescription_profiles", user["id"])
    return {
        "cart": cart, "revision": cart_revision(cart), "balance_credits": balance(connection, user["id"]),
        "lens_options": lens_options(), "stock_issues": stock_issues(cart["items"]),
        "addresses": [{"id": record["id"], "label": record["label"], "city": record["city"]} for record in addresses],
        "prescriptions": [
            {"id": record["id"], "name": record["name"], "ready": record["pd"] is not None or record["right_pd"] is not None}
            for record in prescriptions
        ],
    }


def prepare_checkout(connection, config, user):
    lock_cart(connection, user["id"])
    cart = get_cart(connection, None, user)
    checkout = CheckoutQuote(
        revision=cart_revision(cart), configuration=config.model_dump(exclude={"checkout_epoch"}),
        checkout_epoch=config.checkout_epoch,
    )
    quote = prepare_review(connection, user, checkout)
    return {"kind": "checkout", "checkout_id": quote["checkout_id"], "review_url": f"{ORIGIN}/checkout",
            "total_credits": quote["total_credits"], "balance_credits": quote["balance_credits"], "delivery": quote["delivery"]}


def propose_frame_purchase(connection, args, user):
    options = checkout_options(connection, None, user)
    if any(item["sku"] != args.sku for item in options["cart"]["items"]):
        raise HTTPException(409, "The bag contains other frames. Ask which items the shopper wants to order.")
    require_cart_quantity(connection, args.sku, args.quantity)
    frame = get_product_details(connection, args, user)
    address = next((record for record in options["addresses"] if record["id"] == str(args.address_id)), None)
    if address is None:
        raise HTTPException(409, "Choose one of the shopper’s saved delivery addresses.")
    wearer = next((record for record in options["prescriptions"] if record["id"] == str(args.prescription_id)), None)
    if args.prescription_id and (not wearer or not wearer["ready"]):
        raise HTTPException(409, "The selected prescription is missing or needs a pupillary distance.")
    lens = LENSES[args.lens_code]
    total = (frame["price_credits"] + lens["credits"]) * args.quantity
    if args.max_credits is not None and total > args.max_credits:
        raise HTTPException(409, "This frame and lens choice exceed the shopper’s credit limit.")
    return {
        "frame": {key: value for key, value in frame.items() if key not in {"images", "variants"}},
        "sku": args.sku, "quantity": args.quantity, "total_credits": total,
        "delivery_label": address["label"], "lens_name": lens["name"], "wearer": wearer["name"] if wearer else None,
        "configuration": {
            "address_id": str(args.address_id),
            "pairs": [{"sku": args.sku, "pair_number": number, "lens_code": args.lens_code,
                       "prescription_id": str(args.prescription_id) if args.prescription_id else None}
                      for number in range(1, args.quantity + 1)],
        },
    }


def get_shopping_action(connection, args, user):
    return public_action(load_action(connection, user["id"], args.action_id))


AGENT_TOOLS = {
    "draft_address": Tool("Fill in or correct a delivery address for confirmation. There is one active address form. Set start_new when the shopper asks to save a new address, or use address_id to edit a saved address. Send only supplied fields and list explicit corrections in replace_fields.", AddressDraft, draft_address, account=True, read_only=False),
    "draft_prescription": Tool("Draft a new wearer and prescription for editing and confirmation. Copy supplied values exactly. Leave unknown fields blank.", PrescriptionDraft, draft_prescription, account=True, read_only=False),
    "get_checkout_options": Tool("Get the bag, lens options, saved address labels, and saved wearer names for checkout.", Input, checkout_options, account=True),
    "propose_frame_purchase": Tool("Propose one frame for purchase with known delivery, lens, and prescription choices. In the storefront assistant, the shopper can approve the frame once to add it and open order review.", FramePurchase, propose_frame_purchase, account=True),
    "prepare_checkout": Tool("Open checkout for the current bag with the chosen address, lenses, and prescription options. Replaces any earlier review at the same checkout URL.", AgentCheckout, prepare_checkout, account=True, read_only=False),
    "cancel_checkout": Tool("Cancel checkout and return to the shopper's bag.", Input, cancel_current_checkout, account=True, read_only=False),
    "get_shopping_action": Tool("Check whether a shopping draft is pending, cancelled, or completed. Returns the order ID for a completed purchase.", ActionId, get_shopping_action, account=True),
}


def validation_error(error):
    first = error.errors(include_input=False, include_context=False)[0]
    field = ".".join(map(str, first["loc"]))
    message = first["msg"].removeprefix("Value error, ")
    return HTTPException(422, f"{field}: {message}" if field else message)


@router.get("")
def pending_actions(request: Request):
    with pool.connection() as connection:
        user = profile_user(connection, request)
        rows = connection.execute("""
            SELECT id, kind, status FROM shopping_actions
            WHERE user_id = %s AND kind <> 'checkout' AND status = 'pending' AND expires_at > now()
            ORDER BY created_at DESC LIMIT 10
        """, (user["id"],)).fetchall()
        return {"actions": [public_action(row) for row in rows]}


@router.get("/{action_id}")
def review_action(action_id: UUID, request: Request):
    with pool.connection() as connection:
        user = profile_user(connection, request)
        row = load_action(connection, user["id"], action_id)
        action = public_action(row)
        if action["kind"] == "checkout" and action["status"] != "completed":
            return {**action, "status": "cancelled"}
        if action["status"] != "pending":
            return action
        return {**action, "draft": {key: value for key, value in row["draft"].items() if not key.startswith("_")},
                "editing": bool(row["draft"].get("_address_id")),
                "corrected_fields": row["draft"].get("_corrected_fields", [])}


@router.post("/{action_id}/confirm")
def confirm_action(action_id: UUID, request: Request, details: dict):
    require_origin(request)
    with pool.connection() as connection:
        user = profile_user(connection, request)
        # Keep the same lock order as draft creation and direct checkout.
        lock_cart(connection, user["id"])
        row = load_action(connection, user["id"], action_id, lock=True)
        if row["status"] == "completed":
            return public_action({**row, "status": "completed", "result": result})


@router.delete("/{action_id}")
def cancel_action(action_id: UUID, request: Request):
    require_origin(request)
    with pool.connection() as connection:
        user = profile_user(connection, request)
        row = load_action(connection, user["id"], action_id, lock=True)
        if row["status"] == "completed":
            raise HTTPException(409, "This action already completed.")
        connection.execute("""
            UPDATE shopping_actions SET status = 'cancelled', draft = NULL, draft_key = '' WHERE id = %s
        """, (action_id,))
        return public_action({**row, "status": "cancelled"})
