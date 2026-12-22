"""Shared Pydantic health-check schemas and FastAPI app factory."""

from contextlib import asynccontextmanager
from typing import AsyncGenerator, Literal

from fastapi import FastAPI, Response, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from shared.config import get_settings
from shared.database import check_database_health, close_database
from shared.logging import configure_logging
from shared.redis_client import check_redis_health, close_redis


class HealthResponse(BaseModel):
    """Standardized liveness response."""

    status: Literal["ok"]
    service: str


class ReadinessResponse(BaseModel):
    """Standardized readiness response including backing dependencies."""

    status: Literal["ready", "degraded"]
    service: str
    postgres: bool
    pgvector: bool
    redis: bool
    details: dict[str, str] = {}


def create_service_app(service_name: str, title: str, version: str = "0.1.0") -> FastAPI:
    """Create a FastAPI application with structured logging and health endpoints."""
    settings = get_settings()
    logger = configure_logging(service_name=service_name, level=settings.log_level)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
        logger.info("Starting service")
        yield
        logger.info("Shutting down service")
        await close_database()
        await close_redis()

    app = FastAPI(title=title, version=version, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", response_model=HealthResponse, tags=["health"])
    async def health() -> HealthResponse:
        return HealthResponse(status="ok", service=service_name)

    @app.get("/health/ready", response_model=ReadinessResponse, tags=["health"])
    async def readiness(response: Response) -> ReadinessResponse:
        db_ok, pgvector_ok, db_err = await check_database_health()
        redis_ok, redis_err = await check_redis_health()

        details: dict[str, str] = {}
        if db_err:
            details["postgres_error"] = db_err
        if redis_err:
            details["redis_error"] = redis_err

        all_ok = db_ok and pgvector_ok and redis_ok
        if not all_ok:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

        return ReadinessResponse(
            status="ready" if all_ok else "degraded",
            service=service_name,
            postgres=db_ok,
            pgvector=pgvector_ok,
            redis=redis_ok,
            details=details,
        )

    return app
