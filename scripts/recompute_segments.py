"""Nightly job: re-score every loyalty customer.

Segments use a 30-day window, so they expire even when a customer stops ordering. Checkout
only re-scores the customer who just ordered; this job catches everyone else. Run it once a
day (cron, Windows Task Scheduler or the host's scheduler): `make segments`.
"""

from sqlalchemy import select

from app.analytics.context import AmpIds
from app.db import SessionLocal, engine, init_db
from app.models import Customer, utcnow
from app.services.segments import refresh_segments


def main() -> None:
    init_db(engine)
    now = utcnow()
    changed = 0
    with SessionLocal() as db:
        customer_ids = db.scalars(select(Customer.id)).all()
        for customer_id in customer_ids:
            customer = db.get(Customer, customer_id)
            # No browser here, so no device or session ID: these events carry the user ID only.
            if refresh_segments(db, customer, AmpIds(), now, after_order=False):
                changed += 1
    print(f"Re-scored {len(customer_ids)} customers; {changed} changed segments.")
    print("The app's dispatcher sends the queued events next time it runs.")


if __name__ == "__main__":
    main()
