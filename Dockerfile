# Runs PantryRun in one container for an optional hosted demo.
# SQLite inside the container resets on every redeploy, so the container seeds the catalog
# on start. Point DATABASE_URL at Postgres to keep data across deploys.
FROM python:3.12-slim

RUN pip install --no-cache-dir uv==0.13.12

WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev

COPY . .

EXPOSE 8000
CMD ["sh", "-c", "uv run --no-dev python -m scripts.seed && uv run --no-dev uvicorn app.main:app --host 0.0.0.0 --port 8000"]
