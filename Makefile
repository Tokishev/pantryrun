# Short names for the commands you run most. Every target goes through uv,
# so it always uses the pinned versions in uv.lock.

.PHONY: setup run seed segments test lint simulate

setup:
	uv sync
	uv run playwright install chromium

run:
	uv run uvicorn app.main:app --reload --port 8000

seed:
	uv run python -m scripts.seed

segments:
	uv run python -m scripts.recompute_segments

test:
	uv run ruff check .
	uv run ruff format --check .
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .

simulate:
	uv run python -m scripts.simulate_shoppers --shoppers 60 --seed 7
