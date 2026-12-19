"""Build or refresh semantic vectors for the public frame catalog."""

from functools import lru_cache
from hashlib import sha256
import json
import logging
import math
import os

import httpx
import psycopg
from psycopg.rows import dict_row


MODEL = "text-embedding-3-small"
DIMENSIONS = 512
BATCH_SIZE = 96
URL = "https://api.openai.com/v1/embeddings"
log = logging.getLogger(__name__)


def embedding_client():
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("OPENAI_API_KEY is required to create catalog embeddings.")
    return httpx.Client(
        headers={"Authorization": f"Bearer {key}"},
        timeout=20, transport=httpx.HTTPTransport(retries=1),
    )


def embed(client, texts):
    response = client.post(URL, json={
        "model": MODEL, "input": texts, "dimensions": DIMENSIONS, "encoding_format": "float",
    })
    response.raise_for_status()
    rows = sorted(response.json()["data"], key=lambda item: item["index"])
    if [row["index"] for row in rows] != list(range(len(texts))):
        raise ValueError("The embedding provider returned an unexpected input count.")
    vectors = [row["embedding"] for row in rows]
    if any(len(vector) != DIMENSIONS or not all(map(math.isfinite, vector)) or not any(vector) for vector in vectors):
        raise ValueError("The embedding provider returned an invalid vector.")
    return [json.dumps(vector, separators=(",", ":")) for vector in vectors]


@lru_cache(maxsize=128)
def query_embedding(query):
    # Cache repeat queries and pagination. Exceptions bypass the cache.
    with embedding_client() as client:
        return embed(client, [query])[0]


def semantic_vector(query):
    try:
        return query_embedding(query)
    except (httpx.HTTPError, RuntimeError, KeyError, ValueError):
        log.warning("Catalog query embedding unavailable. Using keyword search.")
        return None


def refresh_catalog():
    with psycopg.connect(autocommit=True, row_factory=dict_row) as connection:
        if not connection.execute("SELECT pg_try_advisory_lock(398257816) AS locked").fetchone()["locked"]:
            raise RuntimeError("A catalog embedding refresh is already running.")
        rows = connection.execute("""
            SELECT s.sku, s.search_text, e.content_hash AS indexed_hash
            FROM skus s LEFT JOIN catalog_embeddings e ON e.sku = s.sku AND e.model = %s
            ORDER BY s.sku
        """, (MODEL,)).fetchall()
        pending = []
        for row in rows:
            # The cleaned search text starts with internal SKU and PKU identifiers.
            # Embed only its category and measured frame attributes.
            description = row["search_text"].split(". ", 2)[-1] if row["search_text"] else ""
            if not description:
                continue
            checksum = sha256(description.encode()).hexdigest()
            if checksum != row["indexed_hash"]:
                pending.append((row["sku"], description, checksum))

        if not pending:
            print(f"Catalog index is current ({len(rows):,} SKUs checked).")
            return

        with embedding_client() as client:
            for start in range(0, len(pending), BATCH_SIZE):
                batch = pending[start : start + BATCH_SIZE]
                vectors = embed(client, [description for _, description, _ in batch])
                with connection.transaction(), connection.cursor() as cursor:
                    cursor.executemany("""
                        INSERT INTO catalog_embeddings (sku, model, content_hash, embedding)
                        VALUES (%s, %s, %s, %s::vector)
                        ON CONFLICT (sku) DO UPDATE
                        SET model = excluded.model, content_hash = excluded.content_hash,
                            embedding = excluded.embedding
                    """, [(sku, MODEL, checksum, vector) for (sku, _, checksum), vector in zip(batch, vectors)])
                print(f"Indexed {start + len(batch):,}/{len(pending):,} changed SKUs.", flush=True)


if __name__ == "__main__":
    try:
        refresh_catalog()
    except httpx.HTTPStatusError as error:
        raise SystemExit(f"Embedding provider rejected the batch (HTTP {error.response.status_code}).") from None
    except (httpx.RequestError, RuntimeError, ValueError):
        raise SystemExit("Could not refresh catalog embeddings. Check provider access and try again.") from None
