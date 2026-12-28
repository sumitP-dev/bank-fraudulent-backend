import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.api.alerts import router as alerts_router
from app.api.events import router as events_router
from app.api.health import router as health_router
from app.api.session import router as session_router
from app.api.staff import router as staff_router
from app.api.transfers import router as transfers_router
from app.config import get_settings
from app.scoring.score import get_model

logger = logging.getLogger(__name__)


def database_unavailable(_: Request, exc: Exception) -> JSONResponse:
    logger.error("Database error: %s", type(exc).__name__)
    return JSONResponse({"detail": "Service unavailable"}, status_code=503)


def create_app() -> FastAPI:
    # API docs are only served in development.
    settings = get_settings()
    is_dev = settings.app_env == "development"
    # A missing or unsuitable model stops the startup instead of failing on every transfer.
    get_model(settings)
    app = FastAPI(
        title="Fraud detection API",
        docs_url="/docs" if is_dev else None,
        redoc_url=None,
        openapi_url="/openapi.json" if is_dev else None,
    )
    # Lets the dashboard, which is served from another address, send its login cookie.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.dashboard_origin],
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type"],
    )
    app.include_router(health_router)
    app.include_router(events_router)
    app.include_router(transfers_router)
    app.include_router(alerts_router)
    app.include_router(session_router)
    app.include_router(staff_router)
    app.add_exception_handler(SQLAlchemyError, database_unavailable)
    return app
