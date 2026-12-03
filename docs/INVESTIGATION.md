# Investigation: where do shoppers drop off, and does the reward bring them back?

> **Status: draft.** Sections marked **TO FILL** need numbers, links and observations from Amplitude. Everything else describes how the data was produced and what to look for.

All traffic is simulated (see [Data](#data)). The delivery-slot problem was planted on purpose to demonstrate the method: finding a drop-off in a funnel, then explaining it with Session Replay. The numbers illustrate the method, not real shopper behaviour.

## The question

Where in the journey from search to order do shoppers drop off, and does the post-checkout survey reward bring members back for a second order?

## Data

`scripts/simulate_shoppers.py` drives real headless Chromium sessions through the running app, so every session has real browser events and a real replay. Each shopper uses a fresh browser context, an `@example.test` email, a made-up address and the test card.

| Persona | Share | Behaviour |
| --- | --- | --- |
| Organic regular | 20% | Searches "organic", buys produce, completes; answers the survey and returns with the reward |
| Butcher counter | 20% | Buys meat and seafood, completes; answers the survey and sometimes redeems |
| Slot-frustrated | 25% | Reaches the delivery-slot page, taps the full same-day slots several times, scrolls to the fee, leaves |
| Browser only | 20% | Searches and adds to cart, never signs up |
| Family stock-up | 15% | Large PantryRun Essentials baskets (20+ units), completes |

First run, 3 December 2026 (`--shoppers 60 --seed 7`): all 60 finished without errors. The survey wasn't built yet, so nobody claimed a reward in that run.

| Step | Shoppers in the run |
| --- | --- |
| Product Searched | 60 |
| Cart Item Added | 60 |
| Checkout Started | 48 (the 12 browse-only shoppers never check out) |
| Delivery Slot Selected | 33 |
| Order Completed | 33 |

**TO FILL:** dates and sizes of later runs, and whether the survey was live for them.

## 1. Where shoppers drop off

Dashboard chart 1: the funnel from Product Searched to Order Completed, 1-hour window, counted per user.

From Amplitude, 3 December 2026 (this includes a few manual test sessions as well as the simulated run):

| Step | Shoppers | Converted from the previous step |
| --- | --- | --- |
| Product Searched | 71 | |
| Cart Item Added | 69 | 97% |
| Checkout Started | 55 | 80% |
| Delivery Slot Selected | 37 | **67%: the biggest drop** |
| Order Completed | 37 | 100% |

18 of the 55 shoppers who started checkout (33%) left at the delivery slot step.

Dashboard: [PantryRun: Where do shoppers drop off, and does the reward bring them back?](https://app.amplitude.com/analytics/morning-waterfall-820600/dashboard/a1mzz870)

Dashboard chart 2: the same funnel broken down by `is_same_day` on the slot step. All 37 shoppers who chose a slot chose a later day (`is_same_day` false); none could choose same day, because every same-day slot was full. The 18 shown as "Did Not Reach Step" are the shoppers lost at the slot page.

| Dashboard chart | Status |
| --- | --- |
| 1. Search to order funnel | Built |
| 2. Drop-off by delivery option | Built |
| 3. Survey → redemption funnel | Built after the survey went live: 38 ordered → 1 answered the survey so far |
| 4. Repeat orders by `holdout_group` | Built. So far 34 members outside the holdout and 4 in it, and no second orders yet, because all orders are from one day. |
| 5. Segment mix | Built, from `Segments Updated`. The segment Identify is sent just after `Order Completed`, so the order event itself doesn't carry the segment. Organic buyers 15, store-brand 11, family stockers 10, plant-based 10. |
| 6. Survey answers | Built, from `[Guides-Surveys] Survey Response String`. The survey's hidden `order_id` field also shows up as numeric values; ignore those bars. |

## 2. Why: the Session Replay

From the slot step of the funnel, open replays of shoppers who dropped there.

Replay: [shopper pr_674f1ab10c6f, 3 Dec 2026](https://app.amplitude.com/analytics/morning-waterfall-820600/session-replay/project/922127/search/replay?sessionReplayId=773f5fd8-c6e2-426e-bff8-37f3db4f9b45%2F1796333211329). The full write-up is in [SESSION_REPLAY.md](SESSION_REPLAY.md#investigation-the-delivery-slot-drop-off).

In short: the shopper browses anonymously, joins PantryRun Perks at checkout (one session, one profile: the server's `Loyalty Account Created` sits in the same replay), reaches the delivery page, taps the greyed same-day slots five times in under three seconds, and leaves without choosing a slot. The open slots and the delivery fee were below the fold.

Privacy, as seen in the replay: the sign-up email and password record only as `****`.

## 3. Does the reward bring members back?

| Question | Chart | Result |
| --- | --- | --- |
| How many answered the survey? | Survey Submitted, uniques; response rate = answered / shown | **TO FILL** |
| How many rewards were issued and used? | Discount Issued vs Discount Redeemed, uniques | **TO FILL** |
| Does the reward loop complete? | Funnel: Order Completed → Survey Submitted → Discount Issued → Discount Redeemed, 30-day window | **TO FILL** |
| Does it lift second orders? | Retention: Order Completed → Order Completed, 30 days, by `holdout_group` | **TO FILL** |
| What do members say they want vs what they buy? | Survey Submitted by Survey Response, against Order Completed by `segments` | **TO FILL** |

The holdout group is 10% of members, only a handful of people with simulated traffic, so any difference is an illustration of the method, not a result.

## Recommendation

Confirmed by the replay:

1. Show the next available slot first, and hide or collapse same-day when it's fully booked.
2. Show the delivery fee in the cart, before checkout, instead of at the bottom of the slot page.
3. Alert on the Checkout Started → Delivery Slot Selected conversion, so a regression is caught early.
