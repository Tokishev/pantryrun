"""The startup upgrade brings a database made by an earlier version (like the hosted demo's
volume) up to date without losing orders or rewards, and running it again changes nothing."""

from datetime import date

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateTable

from app.auth import create_customer
from app.db import init_db, make_engine
from app.models import Base, DeliverySlot, Discount, Order, OrderItem, Product, utcnow
from scripts.seed import seed

# The discounts table as each earlier version made it.
DISCOUNT_COLUMNS = """
    id INTEGER NOT NULL,
    code VARCHAR(20) NOT NULL,
    customer_id INTEGER NOT NULL,
    category VARCHAR(40) NOT NULL,
    percent_off INTEGER NOT NULL,
    source VARCHAR(40) NOT NULL,
    issued_at DATETIME NOT NULL,
    redeemed_at DATETIME,
    PRIMARY KEY (id),
    UNIQUE (code),
    FOREIGN KEY(customer_id) REFERENCES customers (id)"""
OLD_DISCOUNTS = {
    # Before 6 December 2026: no order_id.
    "survey_led": [f"CREATE TABLE discounts ({DISCOUNT_COLUMNS})"],
    # What the first upgrade left on the demo: order_id, unique on its own.
    "one_per_order": [
        f"CREATE TABLE discounts ({DISCOUNT_COLUMNS})",
        "ALTER TABLE discounts ADD COLUMN order_id INTEGER",
        "CREATE UNIQUE INDEX ix_discounts_order_id ON discounts (order_id)",
    ],
}


def old_orders_table(engine):
    """Today's orders table, minus guest checkout: customer_id required, no is_guest."""
    ddl = str(CreateTable(Base.metadata.tables["orders"]).compile(engine)).replace("\t", "    ")
    ddl = ddl.replace("    is_guest BOOLEAN DEFAULT 0 NOT NULL, \n", "")
    return ddl.replace("customer_id INTEGER, ", "customer_id INTEGER NOT NULL, ")


def make_old_database(url, discounts_shape):
    """A database as an earlier version left it: one member, one order with one item, and
    one reward."""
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
    sqlite.execute("DROP TABLE discounts")
    for statement in OLD_DISCOUNTS[discounts_shape]:
        sqlite.execute(statement)
    sqlite.execute("DROP TABLE orders")
    sqlite.execute(old_orders_table(engine))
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
    sqlite.execute(
        "INSERT INTO discounts (id, code, customer_id, category, percent_off, source, issued_at)"
        f" VALUES (1, 'PR-OLDCODE1', {customer_id}, 'general', 10, 'survey',"
        " '2026-12-01 10:00:00')"
    )
    sqlite.commit()
    raw.close()
    return engine, customer_id


@pytest.mark.parametrize("discounts_shape", sorted(OLD_DISCOUNTS))
def test_upgrade_keeps_old_data_and_allows_two_rewards_per_order(tmp_path, discounts_shape):
    engine, customer_id = make_old_database(f"sqlite:///{tmp_path / 'old.db'}", discounts_shape)
    assert "is_guest" not in {c["name"] for c in inspect(engine).get_columns("orders")}

    init_db(engine)
    init_db(engine)  # a second start changes nothing

    after = inspect(engine)
    orders = {c["name"]: c for c in after.get_columns("orders")}
    assert orders["customer_id"]["nullable"] and "is_guest" in orders
    assert ["order_id", "source"] in [
        c["column_names"] for c in after.get_unique_constraints("discounts")
    ]
    assert not [i for i in after.get_indexes("discounts") if i["column_names"] == ["order_id"]]
    with Session(engine) as session:
        order = session.scalar(select(Order))
        assert (order.customer_id, order.is_guest, order.total_cents) == (customer_id, False, 399)
        assert len(session.scalars(select(OrderItem)).all()) == 1
        old = session.scalar(select(Discount))
        assert (old.code, old.order_id) == ("PR-OLDCODE1", None)

        # Now an order can hold a basket and a survey reward, but not two of one kind.
        for code, source in (("PR-BASKET01", "basket"), ("PR-SURVEY01", "survey")):
            session.add(reward(customer_id, order.id, code, source))
            session.commit()
        session.add(reward(customer_id, order.id, "PR-SURVEY02", "survey"))
        with pytest.raises(IntegrityError):
            session.commit()
    engine.dispose()


def reward(customer_id, order_id, code, source):
    return Discount(
        code=code,
        customer_id=customer_id,
        order_id=order_id,
        category="general",
        percent_off=10,
        source=source,
        issued_at=utcnow(),
    )
