"""The outbox: server events are written to a table in the same database transaction as the
business change they describe. If the transaction commits, the event will be sent; if it rolls
back, the event never existed. The dispatcher sends rows later, so Amplitude being slow or
down never blocks a shopper."""

from sqlalchemy.orm import Session

from app.models import AnalyticsOutbox


def enqueue(db: Session, *rows: AnalyticsOutbox) -> None:
    """Add event rows to the caller's transaction. The caller commits."""
    for row in rows:
        db.add(row)
