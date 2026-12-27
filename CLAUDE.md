# Fraud detection backend

API, rules, ML, simulator and AI investigator. The full plan is in `PLAN.md`.
The dashboard lives in a separate repository (`frontend`), so ignore the `dashboard/` folder in the plan.
This repository's root is the plan's `backend/` folder, with `simulator/` and `ml/` beside `app/`.

## Commands

- `make up`: create `.env` if missing, then start Postgres, Redis and the API, and apply migrations
- `make migrate`: apply migrations only
- `uv run alembic revision --autogenerate -m "..."`: new migration; review it by hand (triggers and CHECKs are not detected)
- `make down`: stop everything, keeping data
- `make simulate SEED=42`: write synthetic traffic to `data/seed-42/`. Only evaluation code may read `labels/`
- `make report SEED=42`: replay that traffic through the API and write `reports/seed-42/report.md`
- `make test`: unit tests, no services needed
- `make test-integration`: tests against the running stack
- `make test-latency`: p95 of the evaluate endpoint; run it on its own
- `make lint` / `make format`

Local ports, all on 127.0.0.1: API 8000, Postgres 5434, Redis 6380.

## API keys

Send `X-API-Key`. `SERVICE_API_KEY` is for `/v1/events` and `/v1/transfers/evaluate`; `ANALYST_API_KEY` is for
alerts, resolving and metrics. `REPLAY_MODE=true` lets clients set `occurred_at` and is for simulated data only.

## Database users

- `POSTGRES_USER` owns the database and is for migrations only.
- `fraud_app` is what the API uses. A new table or a new kind of write needs a `GRANT` in its migration.

## Rules

1. Work on **one phase at a time**. Stop after each phase, show the test results, and wait for approval.
2. Write tests with each feature. A phase is done only when every "Done when" item passes.
3. Use synthetic or public data only. Never connect to, scan or test a real bank system.
4. The AI agent is **read-only**. It must never approve, release, block or move money.
5. Every decision must be explainable: store the rules that fired, the score and the evidence.
6. Store money as integer paise, never floats. Store times in UTC.
7. Never commit secrets. Keep `.env` in `.gitignore` and maintain `.env.example`.
8. Do not add services or libraries outside this plan without asking.

## Differences from the plan

- R4 does not count transfers to beneficiaries added at least 30 days ago towards the limit of 10. Counting them
  held most salary runs. The limit of 5 new beneficiaries is unchanged. Known gap: many quick payments to
  established beneficiaries no longer trigger R4.
