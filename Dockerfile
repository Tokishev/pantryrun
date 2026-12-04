# Runs PantryRun in one container (the hosted demo on Fly.io; see fly.toml).
# The catalog is seeded on every start; seeding is idempotent and adds missing delivery slots.
# On Fly, DATABASE_URL points at a mounted volume, so orders and the outbox survive redeploys.
FROM python:3.12-slim

RUN pip install --no-cache-dir uv==0.13.12

WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev

COPY . .

EXPOSE 8000
# --proxy-headers: trust the host's proxy for the client's scheme and IP (Fly terminates HTTPS).
CMD ["sh", "-c", "uv run --no-dev python -m scripts.seed && uv run --no-dev uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
