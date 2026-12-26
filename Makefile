.PHONY: env up migrate down logs simulate test test-integration lint format

env:               ## Create .env with random passwords (never overwrites)
	@python3 scripts/create_env.py

up: env            ## Start Postgres, Redis and the API, then apply migrations
	docker compose up -d --build --wait
	$(MAKE) migrate

migrate:           ## Bring the local database to the latest schema
	uv run alembic upgrade head

down:              ## Stop everything; data is kept
	docker compose down

logs:
	docker compose logs -f api

SEED ?= 42
simulate:          ## Write synthetic traffic to data/seed-$(SEED)
	uv run python -m simulator --seed $(SEED)

test:              ## Unit tests, no services needed
	uv run pytest -m "not integration"

test-integration:  ## Tests against the running stack (make up first)
	uv run --env-file .env pytest -m integration

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff check --fix .
	uv run ruff format .
