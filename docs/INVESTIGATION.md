# Investigation: where do shoppers drop off, and does the reward bring them back?

The answers come from the [Amplitude dashboard](https://app.amplitude.com/analytics/morning-waterfall-820600/dashboard/a1mzz870). Numbers count unique shoppers over the last 30 days, as of 7 December 2026.

**The data is simulated,** and the delivery-slot problem was planted on purpose, to demonstrate the method. The numbers illustrate it; they aren't real behaviour.

## Data

`scripts/simulate_shoppers.py` drives real browsers (headless Chromium) through the app, so every simulated shopper produces real browser events and a real replay. They sign up with `@example.test` emails and pay with the test card. There are five types of shopper:

| Shopper type | Share | Behaviour |
| --- | --- | --- |
| Organic regular | 20% | Joins at checkout, buys produce, rates the order; after 5 stars, comes back to use the 10% |
| Butcher counter | 20% | Orders meat as a guest, joins from the confirmation page, orders again and rates it |
| Slot-frustrated | 25% | Taps the full same-day slots, scrolls past the later days and the fee, leaves |
| Browser only | 20% | Adds to cart, never checks out |
| Family stock-up | 15% | Baskets of 20+ Essentials units; half join at checkout, half order as guests |

The simulator ran on 3, 4 and 6 December, alongside manual test orders made locally and on the live demo. The `env` property on every event tells local and demo traffic apart.

The dashboard has three sections, and this page follows them in order: drop-off and loyalty onboarding (charts 1-2), post-order rewards and retention (charts 3-5), and shopper loyalty and personas (chart 6).

## 1. Drop-off and loyalty onboarding

**Chart 1, the purchase funnel** ([main funnel](TRACKING_PLAN.md#the-journey-it-measures)), within one hour:

| Step | Shoppers | From previous step |
| --- | --- | --- |
| Items Browsed (Product Searched or Product List Viewed) | 180 | |
| Cart Item Added | 171 | 95% |
| Checkout Started | 130 | 76% |
| Delivery Slot Selected | 93 | **72%: the biggest drop** |
| Order Completed | 92 | 99% |

**37 of 130 shoppers (28%) who started checkout never chose a delivery slot.** Every same-day slot is full, so every slot that was chosen is on a later day.

A supporting chart, [Delivery page: do shoppers pick a slot?](https://app.amplitude.com/analytics/morning-waterfall-820600/chart/b2zmlqb9), looks at the slot page on its own (Delivery Options Viewed, tracked since 6 December): 53 shoppers opened it, 39 picked a slot (74%), and all 39 ordered. So shoppers are lost on the slot page itself, not earlier in checkout.

**Chart 2, guest checkout:** 4 shoppers ordered as guests and 3 of them created a PantryRun Perks account from the confirmation page within 24 hours, taking the order onto their new profile.

### Why: the replay

In one replay on the redesigned slot page, a shopper who browsed anonymously and joined at checkout reached the delivery page, tapped today's full slots three times, and left, even though tomorrow's open slots were on the same screen. They wanted same-day delivery and only found out it was fully booked on the slot page. The full walkthrough is in [SESSION_REPLAY.md](SESSION_REPLAY.md#investigation-the-delivery-slot-drop-off).

## 2. Post-order rewards and retention

Measured as planned in [SURVEY.md](SURVEY.md#how-we-measure-it).

| Question | Chart | Result |
| --- | --- | --- |
| Does the rating loop complete? | 3 | 89 members outside the holdout saw the confirmation page → 3 rated the order → 2 gave 5 stars → 1 claimed the 10% → 0 redeemed a reward so far |
| How do members rate orders? | 4 | 8 ratings: two each of 1, 3, 4 and 5 stars |
| Does it lift repeat orders? | 5 | **Not measurable yet.** 95 members in the survey group and 11 in the holdout have ordered, all within the last few days, so too few have had time to come back |

**Why so few ratings:** the free Amplitude plan can't publish a survey, so it runs in test mode and only appears for browsers registered as testers. Simulated shoppers aren't testers, so the ratings come from manual test orders. The loop is shown to work end to end, but its rates don't mean anything yet.

**Reading chart 3's last step:** `Discount Redeemed` doesn't record which kind of reward was used, so it counts basket rewards as well as the survey's 10%.

The holdout is only a handful of simulated members, so any difference would illustrate the method, not prove anything. With real traffic, chart 5 should be read after a full 30 days.

## 3. Shopper loyalty and personas

**Chart 6** counts the members who held each segment in the last 30 days, under the rules in [SEGMENTS.md](SEGMENTS.md): organic buyer 41, store-brand buyer 29, family stocker 25, plant-based 24, meat and seafood lover 15. A member can hold several. Meat and seafood is lowest because it needs meat or seafood in two separate orders.

## Recommendations

1. **Say when same-day is fully booked before the slot page,** for example in the cart, and lead with the next open slot. The redesign, which puts every day in the same compact row, keeps open slots in sight, but the replay shows a shopper who wanted same-day leaving anyway.
2. **Show the delivery fee in the cart**, before checkout, so it isn't a surprise on the slot page.
3. **Set an alert on the slot page's conversion** (Delivery Options Viewed → Delivery Slot Selected), so a capacity problem shows up within a day.
4. **Publish the survey** once the plan allows, then compare repeat orders with the holdout's after 30 days, before deciding whether the 10% pays for itself.
