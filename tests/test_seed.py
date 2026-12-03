"""Checks the seed data the shopping journey and segment rules depend on."""

from datetime import date, timedelta

from sqlalchemy import func, select

from app.models import CATEGORIES, STORE_BRAND, DeliverySlot, Product
from scripts.seed import DAYS_AHEAD, PRODUCTS, SLOT_WINDOWS, seed

TODAY = date(2026, 12, 4)


def test_seed_loads_expected_counts(session):
    products, slots = seed(session, TODAY)

    assert products == len(PRODUCTS) == 40
    assert slots == DAYS_AHEAD * len(SLOT_WINDOWS)
    assert session.scalar(select(func.count()).select_from(Product)) == 40


def test_every_category_and_the_store_brand_are_stocked(session):
    seed(session, TODAY)

    categories = set(session.scalars(select(Product.category)))
    assert categories == set(CATEGORIES)
    assert session.scalar(select(func.count()).where(Product.brand == STORE_BRAND)) >= 5
    assert session.scalar(select(func.count()).where(Product.is_organic)) >= 5


def test_todays_slots_are_full_and_later_slots_are_open(session):
    seed(session, TODAY)

    todays = session.scalars(select(DeliverySlot).where(DeliverySlot.slot_date == TODAY)).all()
    tomorrows = session.scalars(
        select(DeliverySlot).where(DeliverySlot.slot_date == TODAY + timedelta(days=1))
    ).all()
    assert len(todays) == len(SLOT_WINDOWS)
    assert all(slot.is_full for slot in todays)
    assert not any(slot.is_full for slot in tomorrows)


def test_running_seed_again_adds_nothing_new(session):
    seed(session, TODAY)
    assert seed(session, TODAY) == (0, 0)


def test_next_day_run_fills_the_new_today(session):
    seed(session, TODAY)
    tomorrow = TODAY + timedelta(days=1)

    products, slots = seed(session, tomorrow)

    assert products == 0
    assert slots == len(SLOT_WINDOWS)  # only the new last day
    todays = session.scalars(select(DeliverySlot).where(DeliverySlot.slot_date == tomorrow))
    assert all(slot.is_full for slot in todays)
