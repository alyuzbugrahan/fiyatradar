.PHONY: up down fetch-products backfill next-day reset verify samples test

SIM := uv run python -m simulator.cli

up:
	@test -f .env || (echo "Missing .env: run 'cp .env.example .env' first" && exit 1)
	mkdir -p data/store_a simulator/state
	docker compose up -d --build --wait

down:
	docker compose down

fetch-products:
	uv run python -m simulator.scripts.fetch_products

backfill:
	$(SIM) backfill

next-day:
	$(SIM) next-day

reset:
	$(SIM) reset

verify:
	$(SIM) verify

samples:
	$(SIM) samples

test:
	uv run pytest -q
