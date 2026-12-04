"""Sends outbox rows to Amplitude with the Python SDK, in the background.

Each pass:
1. Pick pending rows that are due, mark them "sending" and commit.
2. Hand each to the SDK. The SDK batches and sends on its own thread.
3. The SDK calls on_result() per event: 200 marks the row "sent"; anything else puts it back
   to "pending" with a back-off, or "failed" after MAX_ATTEMPTS. Retries reuse the same
   insert_id, so Amplitude drops duplicates.

If the app stops while rows are "sending", start() puts them back to "pending" on the next run.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from amplitude import (
    Amplitude,
    BaseEvent,
    Config,
    EventOptions,
    EventPlugin,
    Identify,
    PluginType,
)
from sqlalchemy import select, update
from sqlalchemy.orm import sessionmaker

from app.analytics.events import IDENTIFY
from app.models import AnalyticsOutbox, utcnow

log = logging.getLogger(__name__)

POLL_SECONDS = 2
BATCH_SIZE = 100
MAX_ATTEMPTS = 10
MAX_BACKOFF_SECONDS = 300
SENDING_TIMEOUT = timedelta(minutes=5)  # covers the SDK's own in-memory retries
SUCCESS = 200


class EnvPlugin(EventPlugin):
    """Enrichment plugin (Python SDK docs, "Enrich events"): adds `env` to every tracked event,
    matching the browser's plugin in analytics.js. Identify events pass through unchanged."""

    def __init__(self, env: str) -> None:
        super().__init__(PluginType.ENRICHMENT)
        self.env = env

    def track(self, event):
        event.event_properties = {**(event.event_properties or {}), "env": self.env}
        return event


def build_client(api_key: str, env: str) -> Amplitude:
    """The real Amplitude client. Options are from the Python SDK docs."""
    config = Config(
        flush_interval_millis=1000,  # send within about a second; the default is 10 seconds
        flush_max_retries=3,  # short in-memory retries; the outbox owns long-term retries
    )
    client = Amplitude(api_key, config)
    client.add(EnvPlugin(env))
    return client


def backoff(attempts: int) -> timedelta:
    """2, 4, 8 ... seconds, capped at 5 minutes."""
    return timedelta(seconds=min(2**attempts, MAX_BACKOFF_SECONDS))


def to_millis(moment: datetime) -> int:
    return int(moment.replace(tzinfo=UTC).timestamp() * 1000)


class Dispatcher:
    def __init__(self, session_factory: sessionmaker, client) -> None:
        self.session_factory = session_factory
        self.client = client
        # Client-level callback from the SDK docs: called with (event, code, message) for every
        # event. (A per-event callback doesn't work here: the SDK deep-copies each event, and
        # copying a bound method would try to copy this whole dispatcher.)
        self.client.configuration.callback = self.on_result
        self._task: asyncio.Task | None = None

    # --- Lifecycle (called from the FastAPI lifespan in main.py) ----------------------------

    def start(self) -> None:
        self.requeue_in_flight()
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
        # shutdown() flushes the SDK's buffer before the app exits.
        await asyncio.to_thread(self.client.shutdown)

    async def _loop(self) -> None:
        while True:
            try:
                await asyncio.to_thread(self.run_once)
            except Exception:
                log.exception("Analytics dispatcher pass failed; will try again")
            await asyncio.sleep(POLL_SECONDS)

    # --- One pass ----------------------------------------------------------------------------

    def requeue_in_flight(self) -> None:
        """Rows left "sending" by a crash or restart go back to "pending"."""
        with self.session_factory() as db:
            db.execute(
                update(AnalyticsOutbox)
                .where(AnalyticsOutbox.status == "sending")
                .values(status="pending")
            )
            db.commit()

    def run_once(self) -> int:
        """Hand every due pending row to the SDK. Returns how many were handed over."""
        with self.session_factory() as db:
            # A row "sending" past its deadline never got a callback: send it again.
            db.execute(
                update(AnalyticsOutbox)
                .where(
                    AnalyticsOutbox.status == "sending",
                    AnalyticsOutbox.next_attempt_at <= utcnow(),
                )
                .values(status="pending")
            )
            rows = db.scalars(
                select(AnalyticsOutbox)
                .where(
                    AnalyticsOutbox.status == "pending",
                    AnalyticsOutbox.next_attempt_at <= utcnow(),
                )
                .order_by(AnalyticsOutbox.id)
                .limit(BATCH_SIZE)
            ).all()
            for row in rows:
                row.status = "sending"
                row.next_attempt_at = utcnow() + SENDING_TIMEOUT  # deadline for the callback
            db.commit()  # commit before sending, so a fast callback finds the row as "sending"

        for row in rows:
            self.send(row)
        return len(rows)

    def send(self, row: AnalyticsOutbox) -> None:
        options = {
            "user_id": row.user_id,
            "device_id": row.device_id,
            "session_id": row.session_id,
            "insert_id": row.insert_id,
            "time": to_millis(row.created_at),  # the time it happened, not the time it was sent
        }
        if row.event_type == IDENTIFY:
            identify = Identify()
            for key, value in row.user_properties.get("set", {}).items():
                identify.set(key, value)
            for key, value in row.user_properties.get("set_once", {}).items():
                identify.set_once(key, value)
            self.client.identify(identify, EventOptions(**options))
        else:
            event = BaseEvent(
                event_type=row.event_type,
                event_properties=row.event_properties,
                revenue=row.revenue,
                **options,
            )
            self.client.track(event)

    def on_result(self, event, code: int, message: str | None = None) -> None:
        """SDK callback, run on the SDK's thread, once per event."""
        with self.session_factory() as db:
            row = db.scalar(
                select(AnalyticsOutbox).where(AnalyticsOutbox.insert_id == event.insert_id)
            )
            if row is None:
                return
            if code == SUCCESS:
                row.status = "sent"
                row.sent_at = utcnow()
                row.last_error = None
            else:
                row.attempts += 1
                row.last_error = f"{code}: {message}"[:500]
                if row.attempts >= MAX_ATTEMPTS:
                    row.status = "failed"
                    log.error(
                        "Analytics event %s failed for good: %s", row.insert_id, row.last_error
                    )
                else:
                    row.status = "pending"
                    row.next_attempt_at = utcnow() + backoff(row.attempts)
            db.commit()
