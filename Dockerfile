FROM ghcr.io/astral-sh/uv:0.13.6 AS uv

FROM python:3.12-slim
COPY --from=uv /uv /bin/uv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_PYTHON_DOWNLOADS=never
WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache
COPY app ./app
RUN useradd --system --no-create-home appuser
USER appuser
EXPOSE 8000
CMD [".venv/bin/uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
