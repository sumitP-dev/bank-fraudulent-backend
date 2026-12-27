import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.api.alerts import router as alerts_router
from app.api.events import router as events_router
from app.api.health import router as health_router
from app.api.transfers import router as transfers_router
from app.config import get_settings
from app.scoring.score import get_model

logger = logging.getLogger(__name__)


def database_unavailable(_: Request, exc: Exception) -> JSONResponse:
    logger.error("Database error: %s", type(exc).__name__)
    return JSONResponse({"detail": "Service unavailable"}, status_code=503)


def create_app() -> FastAPI:
    # API docs are only served in development.
    is_dev = get_settings().app_env == "development"
    # A missing or unsuitable model stops the startup instead of failing on every transfer.
    get_model(get_settings())
    app = FastAPI(
        title="Fraud detection API",
        docs_url="/docs" if is_dev else None,
        redoc_url=None,
        openapi_url="/openapi.json" if is_dev else None,
    )
    app.include_router(health_router)
    app.include_router(events_router)
    app.include_router(transfers_router)
    app.include_router(alerts_router)
    app.add_exception_handler(SQLAlchemyError, database_unavailable)
    return app
