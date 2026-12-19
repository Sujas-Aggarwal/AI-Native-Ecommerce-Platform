FROM python:3.13-slim

WORKDIR /app
RUN pip install --no-cache-dir "psycopg[binary]==3.2.13"

COPY schema.sql seed.py ./
USER 65534:65534
CMD ["python", "seed.py", "/catalog/catalog.sqlite3"]
