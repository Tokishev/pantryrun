"""Loads the product catalog and the next week of delivery slots.

Safe to run again: it only adds what is missing. Run it daily before simulating shoppers,
because today's slots are always fully booked (the planted same-day flaw from the plan).
"""

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import SessionLocal, engine, init_db
from app.models import (
    BAKERY,
    MEAT_SEAFOOD,
    PANTRY,
    PLANT_PROTEIN,
    PRODUCE,
    STORE_BRAND,
    DeliverySlot,
    Product,
)

# (name, category, brand, price in cents, is_organic). All brands except ours are made up.
PRODUCTS = [
    ("Organic Bananas", PRODUCE, "Green Acre", 199, True),
    ("Organic Baby Spinach", PRODUCE, "Green Acre", 399, True),
    ("Organic Carrots", PRODUCE, "Green Acre", 249, True),
    ("Organic Gala Apples", PRODUCE, "Green Acre", 499, True),
    ("Hass Avocados", PRODUCE, "Sunvale Farms", 349, False),
    ("Roma Tomatoes", PRODUCE, "Sunvale Farms", 299, False),
    ("Yellow Onions", PRODUCE, STORE_BRAND, 179, False),
    ("Russet Potatoes", PRODUCE, STORE_BRAND, 399, False),
    ("Chicken Breast", MEAT_SEAFOOD, "Harbor & Field", 1099, False),
    ("Organic Ground Beef", MEAT_SEAFOOD, "Harbor & Field", 899, True),
    ("Atlantic Salmon Fillet", MEAT_SEAFOOD, "Harbor & Field", 1299, False),
    ("Wild Shrimp", MEAT_SEAFOOD, "Harbor & Field", 1199, False),
    ("Pork Chops", MEAT_SEAFOOD, "Hillside Butchers", 799, False),
    ("Beef Sirloin Steak", MEAT_SEAFOOD, "Hillside Butchers", 1499, False),
    ("Turkey Mince", MEAT_SEAFOOD, STORE_BRAND, 699, False),
    ("Cod Fillets", MEAT_SEAFOOD, STORE_BRAND, 999, False),
    ("Firm Tofu", PLANT_PROTEIN, "Sprout Kitchen", 299, False),
    ("Organic Tempeh", PLANT_PROTEIN, "Sprout Kitchen", 449, True),
    ("Seitan Strips", PLANT_PROTEIN, "Sprout Kitchen", 499, False),
    ("Plant-Based Burgers", PLANT_PROTEIN, "Sprout Kitchen", 699, False),
    ("Organic Edamame", PLANT_PROTEIN, "Green Acre", 349, True),
    ("Red Lentils", PLANT_PROTEIN, STORE_BRAND, 249, False),
    ("Chickpeas", PLANT_PROTEIN, STORE_BRAND, 129, False),
    ("Black Beans", PLANT_PROTEIN, STORE_BRAND, 129, False),
    ("Long Grain Rice", PANTRY, STORE_BRAND, 399, False),
    ("Spaghetti", PANTRY, STORE_BRAND, 179, False),
    ("Canned Tomatoes", PANTRY, STORE_BRAND, 149, False),
    ("Rolled Oats", PANTRY, STORE_BRAND, 299, False),
    ("Organic Peanut Butter", PANTRY, "Green Acre", 549, True),
    ("Extra Virgin Olive Oil", PANTRY, "Sunvale Farms", 999, False),
    ("Wildflower Honey", PANTRY, "Sunvale Farms", 699, False),
    ("Ground Coffee", PANTRY, "Morning Harbor", 899, False),
    ("Sourdough Loaf", BAKERY, "Hearth Bakery", 549, False),
    ("Organic Whole Wheat Bread", BAKERY, "Hearth Bakery", 499, True),
    ("Butter Croissants", BAKERY, "Hearth Bakery", 599, False),
    ("Blueberry Muffins", BAKERY, "Hearth Bakery", 499, False),
    ("Bagels", BAKERY, "Hearth Bakery", 449, False),
    ("Sandwich Bread", BAKERY, STORE_BRAND, 249, False),
    ("Tortilla Wraps", BAKERY, STORE_BRAND, 299, False),
    ("Dinner Rolls", BAKERY, STORE_BRAND, 349, False),
]

SLOT_WINDOWS = ["09:00-11:00", "12:00-14:00", "15:00-17:00", "18:00-20:00"]
SLOT_CAPACITY = 20
DAYS_AHEAD = 7


def seed_products(session: Session) -> int:
    """Add any catalog product not already in the database. Returns how many were added."""
    existing = set(session.scalars(select(Product.name)))
    added = 0
    for name, category, brand, price_cents, is_organic in PRODUCTS:
        if name in existing:
            continue
        session.add(
            Product(
                name=name,
                category=category,
                brand=brand,
                price_cents=price_cents,
                is_organic=is_organic,
            )
        )
        added += 1
    return added


def seed_slots(session: Session, today: date) -> int:
    """Make sure slots exist from today for DAYS_AHEAD days, and that today's are all full."""
    added = 0
    for offset in range(DAYS_AHEAD):
        slot_date = today + timedelta(days=offset)
        for window in SLOT_WINDOWS:
            slot = session.scalar(
                select(DeliverySlot).where(
                    DeliverySlot.slot_date == slot_date, DeliverySlot.slot_window == window
                )
            )
            if slot is None:
                slot = DeliverySlot(slot_date=slot_date, slot_window=window, capacity=SLOT_CAPACITY)
                session.add(slot)
                added += 1
            if offset == 0:
                slot.booked = slot.capacity  # same-day slots are always sold out
    return added


def seed(session: Session, today: date) -> tuple[int, int]:
    products = seed_products(session)
    slots = seed_slots(session, today)
    session.commit()
    return products, slots


def main() -> None:
    init_db(engine)
    with SessionLocal() as session:
        products, slots = seed(session, date.today())
    print(f"Seeded {products} new products and {slots} new delivery slots.")


if __name__ == "__main__":
    main()
