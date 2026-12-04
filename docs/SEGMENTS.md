# Loyalty segments

Every PantryRun Perks member is scored against five rules over their **last 30 days of orders**. A member can hold several segments at once. The result is stored in the `customer_segments` table and sent to Amplitude as the `segments`, `top_affinity` and `orders_30d` user properties.

Code: `app/services/segments.py`. Tests: `tests/test_segments.py`.

## The rules

| Segment | Rule (last 30 days) | Reward it unlocks |
| --- | --- | --- |
| `organic_buyer` | At least 30% of all units bought are organic | 10% off organic produce |
| `meat_seafood_lover` | Meat or seafood in at least 2 separate orders | 10% off the butcher counter (Meat and Seafood) |
| `plant_based` | At least 3 units of plant protein, and no meat or seafood at all | 10% off plant-based protein |
| `store_brand_buyer` | At least 2 units of the PantryRun Essentials brand | The cheapest PantryRun Essentials item in the cart, free |
| `family_stocker` | Any single order of 20 or more units, or an average basket of $120 or more (before delivery) | Free delivery |
| none of the above | | `general`: 10% off the whole order |

Each threshold is a named constant at the top of `segments.py` (`ORGANIC_SHARE`, `MEAT_ORDERS`, `PLANT_UNITS`, `STORE_BRAND_UNITS`, `FAMILY_ORDER_UNITS`, `FAMILY_AVERAGE_BASKET_CENTS`). Changing a rule means changing one number and its tests.

## top_affinity

`top_affinity` is the held segment with the most **qualifying units**; ties go to the segment listed first in the table above. A member with no segment gets `general`. It decides which reward the survey issues.

| Segment | Qualifying units |
| --- | --- |
| `organic_buyer` | Organic units |
| `meat_seafood_lover` | Meat and seafood units |
| `plant_based` | Plant-protein units |
| `store_brand_buyer` | PantryRun Essentials units |
| `family_stocker` | Units in orders of 20 or more |

For `family_stocker`, only big orders count. Counting every unit would make it the top affinity for anyone holding it. A member who qualifies only through a high average basket holds the segment but scores 0 units for affinity.

## When segments are computed

1. **After each order.** `place_order()` re-scores the customer inside the order's own transaction (a few small queries), so the order and the new segments commit together or not at all. It always enqueues an Identify (`orders_30d` just changed) before `Order Completed`, so the order event already carries the new user properties, and a `Segments Updated` event when the segments changed.
2. **Nightly.** `make segments` (`scripts/recompute_segments.py`) re-scores every member, because the 30-day window means segments expire even when someone stops ordering. It only sends events when a member's segments changed. Schedule it with cron, Windows Task Scheduler or the host's scheduler.

The rules themselves (`compute_segments()` and `top_affinity()`) are pure functions: plain order data in, segment names out, no database or network. That's what makes them easy to test at, above and below each threshold, and easy to move into a warehouse job later.

## Known simplification

`orders_30d` is refreshed after each order and whenever segments change, not every night. For a member who stops ordering it can read a little high until their segments next change. Sending the Identify nightly for everyone would fix that at the cost of more events.

## At scale

A real grocer would compute these rules in the warehouse or a CDP from full purchase history, including in-store loyalty cards, and sync the results to Amplitude as user properties. Keeping the segment names and user properties the same means the dashboard and the survey targeting keep working when that move happens.
