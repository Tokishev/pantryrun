"""The startup upgrade brings a database made by an earlier version (like the hosted demo's
volume) up to date without losing orders, and running it again changes nothing."""

from datetime import date

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateTable

from app.auth import create_customer
from app.db import init_db, make_engine
from app.models import Base, DeliverySlot, Discount, Order, OrderItem, Product
from scripts.seed import seed

OLD_COLUMNS = {
    "orders": ["    is_guest BOOLEAN DEFAULT 0 NOT NULL, \n"],
    "discounts": ["    order_id INTEGER, \n", "    UNIQUE (order_id), \n"],
}


def old_shape(engine, table):
    """Today's CREATE TABLE, minus the columns added on 6 Dec 2026."""
    ddl = str(CreateTable(Base.metadata.tables[table]).compile(engine)).replace("\t", "    ")
    for line in OLD_COLUMNS[table]:
        ddl = ddl.replace(line, "")
    ddl = ddl.replace("    FOREIGN KEY(order_id) REFERENCES orders (id)\n", "")
    ddl = ddl.replace("REFERENCES customers (id), \n)", "REFERENCES customers (id)\n)")
    return ddl.replace("customer_id INTEGER, ", "customer_id INTEGER NOT NULL, ")


def make_old_database(url):
    """A database as the previous version left it: one member, one order with one item."""
    engine = make_engine(url)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed(session, date.today())
        customer_id = create_customer(session, "old@example.test", "correct-horse-9").id
        slot_id = session.scalar(select(DeliverySlot.id))
        product_id = session.scalar(select(Product.id))
        session.commit()
    raw = engine.raw_connection()
    sqlite = raw.driver_connection
    sqlite.execute("PRAGMA foreign_keys = OFF")
    for table in ("orders", "discounts"):
        sqlite.execute(f"DROP TABLE {table}")
        sqlite.execute(old_shape(engine, table))
    sqlite.execute(
        "INSERT INTO orders (id, checkout_token, customer_id, slot_id, subtotal_cents,"
        " delivery_fee_cents, discount_cents, total_cents, delivery_address, created_at)"
        f" VALUES (1, 'old-token', {customer_id}, {slot_id}, 399, 0, 0, 399,"
        " '1 Example Street', '2026-12-01 10:00:00')"
    )
    sqlite.execute(
        "INSERT INTO order_items (order_id, product_id, quantity, unit_price_cents)"
        f" VALUES (1, {product_id}, 1, 399)"
    )
    sqlite.commit()
    raw.close()
    return engine, customer_id


def test_upgrade_keeps_old_orders_and_adds_the_new_columns(tmp_path):
    engine, customer_id = make_old_database(f"sqlite:///{tmp_path / 'old.db'}")
    before = inspect(engine)
    assert "is_guest" not in {c["name"] for c in before.get_columns("orders")}

    init_db(engine)
    init_db(engine)  # a second start changes nothing

    after = inspect(engine)
    orders = {c["name"]: c for c in after.get_columns("orders")}
    assert orders["customer_id"]["nullable"] and "is_guest" in orders
    assert "order_id" in {c["name"] for c in after.get_columns("discounts")}
    with Session(engine) as session:
        order = session.scalar(select(Order))
        assert (order.customer_id, order.is_guest, order.total_cents) == (customer_id, False, 399)
        assert len(session.scalars(select(OrderItem)).all()) == 1
        assert session.scalar(select(Discount)) is None
    engine.dispose()
