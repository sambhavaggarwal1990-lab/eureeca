"""Periodic background work. Runs in-process (asyncio task started by the app lifespan).
A PostgreSQL advisory lock makes it safe when several instances run: only one executes a tick."""
from __future__ import annotations

import asyncio
import logging

from sqlalchemy import text

from app.core.config import settings
from app.core.database import SessionLocal, engine
from app.services import bookings, notifications, sessions, storage

log = logging.getLogger("eurecaa.jobs")
LOCK_ID = 7_300_001


def run_once() -> dict:
    """One scheduler tick; also called directly by tests.

    The advisory lock lives on its own dedicated connection for the whole tick: the job
    services commit repeatedly, so a lock taken on a pooled session connection could be
    released/leaked on a different connection."""
    with engine.connect() as lock_conn:
        pg = lock_conn.dialect.name == "postgresql"
        if pg and not lock_conn.execute(text("select pg_try_advisory_lock(:i)"), {"i": LOCK_ID}).scalar():
            return {"skipped": True}
        try:
            with SessionLocal() as db:
                return {
                    "holds_expired": bookings.expire_stale_holds(db),
                    "sessions_completed": sessions.complete_finished_sessions(db),
                    "reminders_queued": sessions.send_reminders(db),
                    "emails_sent": notifications.dispatch_pending(db),
                }
        finally:
            if pg:
                lock_conn.execute(text("select pg_advisory_unlock(:i)"), {"i": LOCK_ID})
                lock_conn.commit()


async def scheduler_loop() -> None:
    while True:
        try:
            result = await asyncio.to_thread(run_once)
            if any(v for v in result.values() if v is not True):
                log.info("jobs: %s", result)
        except Exception:  # noqa: BLE001
            log.exception("scheduler tick failed")
        await asyncio.to_thread(storage.heartbeat)  # throttled to once per 12h; keeps the free storage project active
        await asyncio.sleep(settings.SCHEDULER_INTERVAL_SECONDS)
