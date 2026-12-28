.PHONY: env up migrate staff agent down logs demo simulate report train test test-integration test-latency lint format

env:               ## Create .env with random passwords, or add missing settings
	@python3 scripts/create_env.py

up: env            ## Start Postgres, Redis and the API, with migrations applied
	docker compose up -d --wait postgres redis
	$(MAKE) migrate
	docker compose up -d --build --wait

migrate:           ## Bring the local database to the latest schema
	uv run alembic upgrade head
	uv run python -m scripts.set_db_passwords

ROLE ?= analyst
staff:             ## Add someone who can log in: make staff NAME=asha ROLE=admin
	@uv run python -m scripts.add_staff $(NAME) $(ROLE)

agent:             ## Start the AI investigator; needs ANTHROPIC_API_KEY in .env
	docker compose up -d --build agent
	docker compose logs --tail 5 agent

down:              ## Stop everything; data is kept
	docker compose --profile agent down

logs:
	docker compose logs -f api

demo:              ## Run scenario B against the running API, to look at in the dashboard
	@uv run --env-file .env python -m ml.demo

SEED ?= 42
simulate:          ## Write synthetic traffic to data/seed-$(SEED)
	uv run python -m simulator --seed $(SEED)

report:            ## Measure detection on simulated traffic; writes reports/seed-$(SEED)/
	uv run --env-file .env python -m ml.evaluate --seed $(SEED) $(ARGS)

train:             ## Train the ML models and compare them with the rules; writes reports/ml/
	uv run --env-file .env python -m ml.train

test:              ## Unit tests, no services needed
	uv run pytest -m "not integration and not latency"

test-integration:  ## Tests against the running stack (make up first)
	uv run --env-file .env pytest -m integration

test-latency:      ## p95 response time of the evaluate endpoint; run it on its own
	uv run --env-file .env pytest -m latency -s

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff check --fix .
	uv run ruff format .
