from fastapi import FastAPI

from app.api.health import router as health_router
from app.config import get_settings


def create_app() -> FastAPI:
    # API docs are only served in development.
    is_dev = get_settings().app_env == "development"
    app = FastAPI(
        title="Fraud detection API",
        docs_url="/docs" if is_dev else None,
        redoc_url=None,
        openapi_url="/openapi.json" if is_dev else None,
    )
    app.include_router(health_router)
    return app
