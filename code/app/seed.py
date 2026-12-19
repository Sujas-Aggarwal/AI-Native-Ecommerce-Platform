"""Bootstrap the shop database from the cleaned SQLite snapshot."""

import argparse
from contextlib import closing
import os
from pathlib import Path
from random import Random
import sqlite3

import psycopg
from psycopg import sql


FIRST_NAMES = (
    "Aarav", "Aditi", "Advait", "Ananya", "Dev", "Diya", "Farah", "Ishaan",
    "Ishita", "Kabir", "Kiara", "Meera", "Mira", "Neel", "Nisha", "Rohan",
    "Sana", "Sara", "Tara", "Veer",
)
LAST_NAMES = (
    "Banerjee", "Das", "Desai", "Gupta", "Iyer", "Jain", "Joshi", "Kapoor",
    "Khan", "Kumar", "Mehta", "Menon", "Naik", "Patel", "Rao", "Roy",
    "Shah", "Sharma", "Singh", "Varma",
)

CATALOG_TABLES = ("images", "frame_tags", "frame_clusters", "frame_neighbors")
MIN_PRICE = 1_000
MAX_PRICE = 10_000
DEMO_USERS = 1_000


def copy_catalog(source, target):
    rng = Random("catalog-prices-v1")
    base_prices = {
        pku: rng.randint(MIN_PRICE, MAX_PRICE)
        for (pku,) in source.execute("SELECT DISTINCT pku FROM skus ORDER BY pku")
    }

    with target.copy("COPY products (pku, base_price_credits) FROM STDIN") as copy:
        for pku, base in base_prices.items():
            copy.write_row((pku, base))

    variants = source.execute("SELECT * FROM skus ORDER BY sku")
    pku_index = [column[0] for column in variants.description].index("pku")
    columns = [sql.Identifier(column[0]) for column in variants.description]
    columns.append(sql.Identifier("price_credits"))
    statement = sql.SQL("COPY skus ({}) FROM STDIN").format(sql.SQL(", ").join(columns))
    sku_count = 0
    with target.copy(statement) as copy:
        for row in variants:
            base = base_prices[row[pku_index]]
            spread = min(50, base // 100)
            price = rng.randint(max(MIN_PRICE, base - spread), min(MAX_PRICE, base + spread))
            copy.write_row((*row, price))
            sku_count += 1

    for table in CATALOG_TABLES:
        # Both schemas use the same column names. Pass JSON text through COPY
        # so PostgreSQL can parse it directly into jsonb.
        rows = source.execute(f'SELECT * FROM "{table}"')
        columns = sql.SQL(", ").join(sql.Identifier(column[0]) for column in rows.description)
        statement = sql.SQL("COPY {} ({}) FROM STDIN").format(sql.Identifier(table), columns)
        with target.copy(statement) as copy:
            for row in rows:
                copy.write_row(row)

    return sku_count, len(base_prices)


def seed_users(target):
    rng = Random("demo-users-v1")
    with target.copy("COPY users (email, display_name, is_demo) FROM STDIN") as copy:
        for number in range(1, DEMO_USERS + 1):
            name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
            copy.write_row((f"shopper{number:04d}@example.test", name, True))

    target.execute(
        "INSERT INTO users (email, display_name, role) VALUES (%s, %s, 'owner')",
        (
            os.environ.get("OWNER_EMAIL", "owner@example.test").strip().lower(),
            os.environ.get("OWNER_NAME", "Store Owner").strip(),
        ),
    )
    target.execute("INSERT INTO credit_wallets (user_id) SELECT id FROM users")
    users = target.execute("SELECT id, is_demo FROM users ORDER BY id").fetchall()
    with target.copy(
        "COPY credit_transactions (user_id, amount_credits, reference, description) FROM STDIN"
    ) as copy:
        for user_id, is_demo in users:
            credits = rng.randint(5_000, 30_000) if is_demo else 100_000
            copy.write_row((user_id, credits, "opening-balance", "Seeded app credits"))


def bootstrap(catalog):
    with psycopg.connect() as connection, connection.cursor() as target:
        target.execute("SELECT pg_advisory_xact_lock(398257814)")
        target.execute("""
            CREATE TABLE IF NOT EXISTS shop_bootstrap (
                name text PRIMARY KEY,
                completed_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        target.execute("SELECT 1 FROM shop_bootstrap WHERE name = 'initial_seed'")
        if target.fetchone():
            print("Shop database is already seeded.")
            return

        schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        target.execute(schema)

        source_uri = f"{catalog.resolve().as_uri()}?mode=ro&immutable=1"
        with closing(sqlite3.connect(source_uri, uri=True)) as source:
            sku_count, pku_count = copy_catalog(source, target)
        seed_users(target)
        target.execute("INSERT INTO shop_bootstrap (name) VALUES ('initial_seed')")

    print(f"Seeded {sku_count:,} SKUs, {pku_count:,} PKUs, {DEMO_USERS:,} demo users, and one owner.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path, help="Path to the cleaned catalog.sqlite3 file")
    bootstrap(parser.parse_args().catalog)
