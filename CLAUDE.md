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
- `make report SEED=42 ARGS=--rules-only`: the same with the ML score switched off
- `make train`: train both models, compare them with the rules, write `reports/ml/report.md` and `ml/artifacts/`
- `make test`: unit tests, no services needed
- `make test-integration`: tests against the running stack
- `make test-latency`: p95 of the evaluate endpoint; run it on its own
- `make lint` / `make format`

Local ports, all on 127.0.0.1: API 8000, Postgres 5434, Redis 6380.

## Access

- Bank systems send `X-API-Key: SERVICE_API_KEY` to `/v1/events` and `/v1/transfers/evaluate`, and can do nothing else.
- Staff log in at `/v1/session` and get a cookie. `make staff NAME=asha ROLE=admin` adds the first person.
- Roles are checked on the server for every request: `CurrentStaff` for analysts and admins, `CurrentAdmin` for admins.
- Changes need the `Origin` in `DASHBOARD_ORIGIN`, so other websites cannot use someone's login.
- Every staff action writes an audit entry with the person's username.
- `REPLAY_MODE=true` lets clients set `occurred_at` and is for simulated data only.
- `make demo` runs scenario B against the running API.

## AI investigator

- `make agent` starts it as its own container, with the LLM chosen by `LLM_PROVIDER` in `.env`. Without it, alerts
  simply wait for a person.
  - `ollama`: free, runs on this computer. Start it with `brew services run ollama`. `LLM_MODEL=qwen3:8b`.
  - `claude`: needs `ANTHROPIC_API_KEY`, costs money and sends masked case data to Anthropic.
- Small local models get comparisons wrong, so a tool should state such a fact instead of leaving it to the model.
- It only writes reports. Never give it another tool, another database grant, or the API's password.
- Nothing reaches the LLM unmasked: ids go through `Masker.alias`, remarks through `safe_remarks`.
- Tests use `tests/fake_llm.py`. No test may need a key or call a real LLM.
- Another provider: write a class like `app/agent/ollama.py` and add it to `make_llm`.

## Database users

- `POSTGRES_USER` owns the database and is for migrations only.
- `fraud_agent_read` (the investigator's tools) can only read; `fraud_agent_write` can only write reports.
- `fraud_app` is what the API uses. A new table or a new kind of write needs a `GRANT` in its migration.

## ML score

- `app/scoring/model.json` is the live model, an Isolation Forest. A new one goes live only by copying it there from
  `ml/artifacts/`, then rebuilding the API. Never use pickle files.
- It can turn ALLOW into STEP_UP and nothing else. `ML_ENABLED=false` switches it off.
- Changing `app/features/vector.py` or what a feature means requires `make train` and a new model file.
- XGBoost is trained for the comparison only. It did not beat tuned rules and missed the unseen slow drain.
- Never train or tune on `TEST_SEEDS`.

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
