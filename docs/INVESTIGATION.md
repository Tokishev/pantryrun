# Investigation: where do shoppers drop off, and does the reward bring them back?

Answered on the [Amplitude dashboard](https://app.amplitude.com/analytics/morning-waterfall-820600/dashboard/a1mzz870). Numbers are from 4 December 2026, last 30 days, per user. Chart numbers are the dashboard's current ones (rebuilt 6 December 2026).

**The data is simulated** and the delivery-slot flaw was planted, to demonstrate the method. The numbers illustrate it; they aren't real behaviour.

## Data

`scripts/simulate_shoppers.py` drives real headless Chromium sessions through the app, so every shopper has real browser events and a real replay, with an `@example.test` email and the test card.

| Persona | Share | Behaviour |
| --- | --- | --- |
| Organic regular | 20% | Buys produce; answers the survey and returns with the reward |
| Butcher counter | 20% | Buys meat and seafood; answers the survey, sometimes redeems |
| Slot-frustrated | 25% | Taps the full same-day slots, scrolls to the fee, leaves |
| Browser only | 20% | Adds to cart, never signs up |
| Family stock-up | 15% | Baskets of 20+ Essentials units |

Runs: 3 December (60 shoppers, before the survey was live) and 4 December (stopped part-way, 20 orders), plus a few manual test orders locally and on the hosted demo. `env` on every event tells them apart.

## 1. Where shoppers drop off

Chart 1, the [main funnel](TRACKING_PLAN.md#funnel):

| Step | Shoppers | From previous step |
| --- | --- | --- |
| Product Searched or Product List Viewed | 102 | |
| Cart Item Added | 98 | 96% |
| Checkout Started | 77 | 79% |
| Delivery Slot Selected | 54 | **70%: the biggest drop** |
| Order Completed | 54 | 100% |

**23 of 77 shoppers (30%) who started checkout left at the delivery slot step.** Split by `is_same_day`, all 54 who chose a slot chose a later day, because every same-day slot was full. Chart 2 now isolates the slot page itself (Delivery Options Viewed → Delivery Slot Selected).

The sign-up gate (charted until 6 December): 21 guests started checkout, all 21 joined, 16 chose a slot. Nobody stopped at the gate, by construction: every simulated persona that reached checkout joined. It only covers 4 December, when `is_member` was added to `Checkout Started`. *The gate was removed on 6 December: guests now check out without an account, and Order Completed carries `is_member`, so the same question becomes "how many guest orders, and how many of those shoppers join afterwards?" That is chart 3 now.*

## 2. Why: the replay

A shopper who browsed anonymously and joined at checkout reached the delivery page, tapped the full same-day slots five times in three seconds, and left. The open slots and the delivery fee were below the fold. Walkthrough: [SESSION_REPLAY.md](SESSION_REPLAY.md#investigation-the-delivery-slot-drop-off).

## 3. Does the reward bring members back?

Measured as planned in [SURVEY.md](SURVEY.md#how-we-measure-it).

| Question | Result |
| --- | --- |
| Does the loop complete? (chart 4) | Yes: 56 ordered → 16 answered (29%) → 15 claimed a reward → 5 redeemed it (33% of claimed) |
| Does it lift second orders? (chart 7) | **Not measurable yet.** 50 members outside the holdout and 6 in it have ordered, all on 3–4 December, so nobody has had a day to come back. The 5 redemptions were same-day orders, which day-based retention doesn't count. |
| Do members want what they buy? (chart 6, and the earlier survey's answers) | Answers: meat and seafood 5, organic 5, family shops 4, Essentials 1. Segments: organic 21, store-brand 17, plant-based 16, family 15, meat and seafood 1. |

**Say vs buy:** 5 members asked for meat and seafood, but only 1 holds that segment, because it needs meat in 2 separate orders ([SEGMENTS.md](SEGMENTS.md)) and most shoppers have ordered once. Since the reward follows the segment, those first-time shoppers get a reward for something else.

The holdout is a handful of simulated members, so any difference would illustrate the method, not prove it. With real traffic, read chart 7 after a full 30-day reward cycle.

*Since 6 December the survey is a 1–5 star rating ([SURVEY.md](SURVEY.md)): 1 star asks what went wrong, 5 stars earns 10% off. Results above are from the earlier reward survey and the charts that measured it; on the dashboard, chart 4 now follows confirmation → rating → 5 stars → reward → redemption, and chart 5 shows the star ratings. The same holdout comparison (chart 7) applies. Every member order also earns a basket reward again (`Discount Issued`, `source` = `basket`), holdout included, so chart 4 counts only `source` = `survey` rewards.*

## Recommendations

1. Show the next available slot first, and collapse same-day when it's fully booked. *Partly done on 6 December: every day, today included, now uses the same compact four-slot row, so open slots are no longer below the fold.*
2. Show the delivery fee in the cart, before checkout.
3. Alert on the Delivery Options Viewed → Delivery Slot Selected conversion (the event was added after this investigation to isolate the slot page).
4. Base the reward on the survey answer as well as the segment, so first-time shoppers get what they asked for.
