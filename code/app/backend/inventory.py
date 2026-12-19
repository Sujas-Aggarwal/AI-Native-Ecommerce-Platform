from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from auth import lookup_user, require_origin
from db import pool


Availability = Literal["all", "in_stock", "out_of_stock", "restocking"]
INVENTORY_JOIN = "JOIN storefront_inventory stock ON stock.sku = s.sku"
AVAILABILITY_FILTER = """
    AND (%(availability)s = 'all'
      OR (%(availability)s = 'out_of_stock' AND stock.stock_quantity = 0)
      OR stock.availability = %(availability)s)
"""
router = APIRouter(prefix="/api/inventory")


def lock_inventory(connection, skus):
    rows = connection.execute("""
        SELECT sku, stock_quantity, restock_on FROM sku_inventory
        WHERE sku = ANY(%s) ORDER BY sku FOR NO KEY UPDATE
    """, (skus,)).fetchall()
    return {row["sku"]: row for row in rows}


def require_cart_quantity(connection, sku, quantity):
    stock = connection.execute("SELECT stock_quantity FROM sku_inventory WHERE sku = %s", (sku,)).fetchone()
    if stock is None:
        raise HTTPException(404, "Frame not found.")
    if stock["stock_quantity"] == 0:
        raise HTTPException(409, "This frame is out of stock. Choose another frame.")
    if quantity > stock["stock_quantity"]:
        raise HTTPException(409, "This frame has limited stock. Try a lower quantity.")


def stock_issues(items, *, locked=None):
    return [
        {"sku": item["sku"], "quantity": item["quantity"]}
        for item in items
        if (item["stock_issue"] if locked is None else item["quantity"] > locked[item["sku"]]["stock_quantity"])
    ]


def require_stock(items, *, locked=None):
    if stock_issues(items, locked=locked):
        raise HTTPException(409, "Stock changed. Update or remove unavailable quantities in your bag and try again.")


def record_sale(connection, order_id, items):
    with connection.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO inventory_transactions (sku, quantity_delta, reason, order_id)
            VALUES (%s, %s, 'Order placed', %s)
        """, [(item["sku"], -item["quantity"], order_id) for item in items])


class StockAdjustment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    stock_quantity: int = Field(ge=0, le=1_000_000)
    expected_stock_quantity: int = Field(ge=0, le=1_000_000)
    restock_on: date | None
    expected_restock_on: date | None
    reason: str = Field(min_length=1, max_length=180)


def require_owner(connection, request):
    user = lookup_user(connection, request)
    if user is None:
        raise HTTPException(401, "Sign in to manage inventory.")
    if user["role"] != "owner":
        raise HTTPException(403, "Inventory management is available to the store owner.")
    return user


def inventory_details(connection, sku):
    item = connection.execute("""
        SELECT skus.sku, skus.category, skus.frame_shape, skus.frame_color,
               inventory.stock_quantity, inventory.restock_on, stock.availability, stock.stock_status
        FROM skus
        JOIN sku_inventory inventory USING (sku)
        JOIN storefront_inventory stock USING (sku)
        WHERE skus.sku = %s
    """, (sku,)).fetchone()
    if item is None:
        raise HTTPException(404, "Frame not found.")
    item["transactions"] = connection.execute("""
        SELECT id, quantity_delta, reason, order_id, actor_user_id, created_at
        FROM inventory_transactions WHERE sku = %s ORDER BY id DESC LIMIT 25
    """, (sku,)).fetchall()
    return item


@router.get("/{sku}")
def read_inventory(sku: int, request: Request):
    with pool.connection() as connection:
        require_owner(connection, request)
        return inventory_details(connection, sku)


@router.put("/{sku}")
def adjust_inventory(sku: int, adjustment: StockAdjustment, request: Request):
    require_origin(request)
    with pool.connection() as connection:
        user = require_owner(connection, request)
        current = lock_inventory(connection, [sku]).get(sku)
        if current is None:
            raise HTTPException(404, "Frame not found.")
        if (current["stock_quantity"] != adjustment.expected_stock_quantity
                or current["restock_on"] != adjustment.expected_restock_on):
            raise HTTPException(409, "Inventory changed. Reload this SKU before updating it.")
        if current["restock_on"] != adjustment.restock_on:
            today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
            if adjustment.restock_on is not None and adjustment.restock_on < today:
                raise HTTPException(422, "Choose today or a future restock date.")
            connection.execute("UPDATE sku_inventory SET restock_on = %s WHERE sku = %s", (adjustment.restock_on, sku))
        delta = adjustment.stock_quantity - current["stock_quantity"]
        if delta:
            connection.execute("""
                INSERT INTO inventory_transactions (sku, quantity_delta, reason, actor_user_id)
                VALUES (%s, %s, %s, %s)
            """, (sku, delta, adjustment.reason, user["id"]))
        return inventory_details(connection, sku)
