# Loyalty segments

Each member is scored against five rules over their **last 30 days of orders** and can hold several segments. Results go to Amplitude as the `segments`, `top_affinity` and `orders_30d` user properties, for analysis. The same categories pick each order's **basket reward** (below). The 5-star survey reward is separate: always 10% off the order ([SURVEY.md](SURVEY.md)).

Code: `app/services/segments.py`. Tests: `tests/test_segments.py`.

## Rules

| Segment | Rule (last 30 days) | Basket reward for an order that leans this way |
| --- | --- | --- |
| `organic_buyer` | At least 30% of units are organic | 10% off organic produce |
| `meat_seafood_lover` | Meat or seafood in at least 2 separate orders | 10% off Meat and Seafood |
| `plant_based` | At least 3 units of plant protein and no meat or seafood | 10% off plant-based protein |
| `store_brand_buyer` | At least 2 PantryRun Essentials units | Cheapest Essentials item in the cart, free |
| `family_stocker` | One order of 20+ units, or an average basket of $120+ | Free delivery |
| none | | `general`: 10% off the order |

Each threshold is a named constant at the top of `segments.py`, so changing a rule means changing one number and its tests.

**`top_affinity`** is the held segment with the most qualifying units (ties go to the first in the table). For `family_stocker` only units in 20+ unit orders count, otherwise it would win for everyone who holds it.

## Basket reward

Every member order earns one reward from the table's last column, picked from **that order alone** (`basket_affinity`): the category with the most qualifying units in it, ties to the first in the table, `general` if nothing counts. The thresholds don't apply (except that only a 20+ unit order counts for `family_stocker`), so a first order already gets a matched reward. It's issued in the order's own transaction (`Discount Issued`, `source` = `basket`). Guest orders don't earn one.

## When they're computed

1. **After each member order,** inside the order's transaction, so the order and its segments commit together. The Identify is queued before `Order Completed`, so the order already carries the new user properties; `Segments Updated` is queued only when segments changed.
2. **When a guest joins,** after their guest orders are attached to the new account.
3. **Nightly,** with `make segments`, because the 30-day window lets segments expire when someone stops ordering.

The rules are pure functions (order data in, segment names out), so each threshold is easy to test.

**Simplification:** `orders_30d` isn't refreshed nightly, so for a member who stops ordering it can read high until their segments next change.
