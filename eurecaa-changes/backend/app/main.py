from __future__ import annotations

import asyncio
import contextlib
import logging

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal, get_db
from app.core.errors import install_error_handlers
from app.core.ratelimit import check_rate, client_ip
from app.routers import (admin, auth, bookings, classes, contact, dashboard, notifications, payments, reviews, sessions,
                         teachers, users, verification)
from app.services.reference import bootstrap
from app.tasks.jobs import scheduler_loop

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("eurecaa")


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    settings.validate_for_runtime()
    settings.validate_storage()
    if settings.STORAGE_BACKEND.lower() == "local" and settings.is_production:
        log.warning("STORAGE_BACKEND=local: uploaded files are lost on every restart unless a persistent disk is attached.")
    if settings.PAYMENT_PROVIDER == "mock":
        log.warning("PAYMENT_PROVIDER=mock: payments are SIMULATED, no real money moves.")
    with SessionLocal() as db:
        bootstrap(db)
    task = asyncio.create_task(scheduler_loop()) if settings.SCHEDULER_ENABLED else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.APP_NAME, version="1.0.0", lifespan=lifespan,
        description="Backend for EURECAA: skill-sharing between college students and verified educators.",
        docs_url="/docs", redoc_url="/redoc", openapi_url="/openapi.json")
    install_error_handlers(app)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=False,
                       allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
                       allow_headers=["Authorization", "Content-Type"], max_age=600)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        if request.url.path != "/health" and "/webhook" not in request.url.path and request.method != "OPTIONS":
            check_rate(f"global:{client_ip(request)}", settings.GLOBAL_RATE_LIMIT_PER_MINUTE)
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if not request.url.path.startswith(("/docs", "/redoc", "/openapi")):
            response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        if settings.is_production:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response

    prefix = "/api/v1"
    for r in (auth.router, users.users_router, users.profiles_router, verification.router, teachers.router,
              classes.router, classes.categories_router, classes.config_router, bookings.router,
              bookings.enrollments_router, payments.router, sessions.router, notifications.router, reviews.router,
              dashboard.router, contact.router, admin.router):
        app.include_router(r, prefix=prefix)

    @app.get("/health", tags=["meta"])
    def health(db: Session = Depends(get_db)):
        db.execute(text("select 1"))
        return {"status": "ok", "payments": settings.PAYMENT_PROVIDER, "storage": settings.STORAGE_BACKEND}

    return app


app = create_app()
