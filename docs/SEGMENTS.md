# Loyalty segments

A segment is a label for how a member shops, such as "organic buyer". Each member is checked against five rules using their orders from the **last 30 days**, and can hold several segments at once.

Segments are sent to Amplitude as user properties (`segments`, `top_affinity` and `orders_30d`) for analysis. The same categories also decide the **basket reward** each member order earns (see below). The 5-star survey reward is separate: always 10% off the next order ([SURVEY.md](SURVEY.md)).

Code: `app/services/segments.py`. Tests: `tests/test_segments.py`.

## Rules

| Segment | Rule (last 30 days of orders) | Basket reward for an order that leans this way |
| --- | --- | --- |
| `organic_buyer` | At least 30% of the units bought are organic | 10% off organic produce |
| `meat_seafood_lover` | Meat or seafood in at least 2 separate orders | 10% off meat and seafood |
| `plant_based` | At least 3 units of plant protein, and no meat or seafood | 10% off plant-based protein |
| `store_brand_buyer` | At least 2 units of PantryRun Essentials, the store brand | The cheapest Essentials item in the cart, free |
| `family_stocker` | One order of 20+ units, or an average basket of $120+ | Free delivery |
| none | | `general`: 10% off the order |

Each threshold is a named constant at the top of `segments.py`, so changing a rule means changing one number and its tests.

**`top_affinity`** is the member's strongest segment: the one they hold with the most qualifying units (ties go to the one listed first above). For `family_stocker`, only units in orders of 20 or more count; otherwise it would win for everyone who holds it.

## Basket reward

Every member order earns one reward from the last column of the table. It's chosen from **that order alone**: the category with the most qualifying units in the basket, ties going to the one listed first, or `general` if nothing counts. The 30-day thresholds don't apply here (except that only an order of 20+ units counts for `family_stocker`), so even a first order gets a matched reward.

The reward is issued in the same transaction as the order and recorded as `Discount Issued` with `source` = `basket`. Guest orders don't earn one. In the code, this choice is `basket_affinity`.

## When segments are calculated

1. **After each member order,** in the same transaction as the order, so the order and the member's new segments are saved together. The Identify call (user properties) is saved before `Order Completed`, so the order event already carries the new segments. `Segments Updated` is sent only when something changed.
2. **When a guest joins,** after their guest orders move to the new account.
3. **Every night,** with `make segments`. Because the window is 30 days, segments expire when someone stops ordering, and only a regular job notices that.

Each rule is a plain function that takes order data and returns segment names, so every threshold is easy to test.

**A known shortcut:** the nightly job doesn't refresh `orders_30d`, so for a member who stops ordering it can stay too high until their segments next change.
