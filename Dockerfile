FROM ghcr.io/astral-sh/uv:0.13.6 AS uv

FROM python:3.12-slim AS base
COPY --from=uv /uv /bin/uv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_PYTHON_DOWNLOADS=never
WORKDIR /srv
RUN useradd --system --no-create-home appuser
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-default-groups --no-cache

# The AI investigator: the same code plus the LLM library.
FROM base AS agent
RUN uv sync --frozen --no-default-groups --group agent --no-cache
COPY app ./app
USER appuser
CMD [".venv/bin/python", "-m", "app.agent.worker"]

# The API comes last, so it is what a plain "docker build" makes.
FROM base AS api
COPY app ./app
USER appuser
EXPOSE 8000
CMD [".venv/bin/uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
