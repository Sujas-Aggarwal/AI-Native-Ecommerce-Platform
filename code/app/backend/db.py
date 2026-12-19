from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


pool = ConnectionPool(
    open=False, min_size=1, max_size=8, kwargs={"row_factory": dict_row},
)


def initialize():
    with pool.connection() as connection:
        connection.execute("SELECT pg_advisory_xact_lock(398257814)")
        connection.execute(Path(__file__).with_name("shop.sql").read_text(encoding="utf-8"))
        # Add demo opening balances only for new SKUs. Existing counts and forecasts survive restarts.
        new_stock = connection.execute("""
            INSERT INTO sku_inventory (sku, restock_on)
            SELECT sku, CASE WHEN sku % 10 = 6 AND sku > 25
                             THEN (now() AT TIME ZONE 'Asia/Kolkata')::date + 7 END
            FROM skus ORDER BY sku ON CONFLICT DO NOTHING
            RETURNING sku
        """).fetchall()
        with connection.cursor() as cursor:
            cursor.executemany("""
                INSERT INTO inventory_transactions (sku, quantity_delta, reason)
                VALUES (%s, %s, 'Opening demo stock')
            """, [(row["sku"], 5 + row["sku"] % 26) for row in new_stock
                  if row["sku"] <= 25 or row["sku"] % 10 not in (6, 7)])
        connection.execute("DELETE FROM shopping_actions WHERE expires_at <= now()")
