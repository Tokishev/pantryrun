# Tracking plan

Twelve custom events and six user properties: enough to find the drop-off, trigger the survey and measure its reward.

- **Naming:** events are Object + past-tense verb in Title Case (`Cart Item Added`); properties are snake_case; money is dollars as a number (`3.99`).
- **Browser or server:** what a shopper sees or attempts is tracked in the browser; what the business records as true is tracked from the server, after the commit, through the outbox.
- **On every event:** `env` (`local` or `demo`), added by an enrichment plugin in `analytics.js` and `EnvPlugin` in `dispatcher.py`. Identify events don't carry it.
- **Never sent:** email, name, address, phone or card details.

## Browser events

Tracked in `app/static/js/analytics.js` from `data-amp-*` attributes. Page events fire once per arrival, not on reload.

| Event | Fires when | Properties | Why |
| --- | --- | --- | --- |
| Product Searched | Search results load | `search_term`, `results_count` | Funnel step 1; zero-result searches show catalog gaps |
| Product List Viewed | A category or the full list loads | `category` (or `all`), `results_count` | Funnel step 1 for shoppers who browse |
| Cart Item Added | "Add to cart" is submitted | `product_id`, `category`, `brand`, `price`, `is_organic`, `source` | Funnel step 2; product affinity |
| Checkout Started | The cart's Checkout button is clicked, before the sign-up gate | `cart_value`, `item_count`, `is_member` | Funnel step 3; guests who stop at the gate still count |
| Delivery Slot Selected | An open slot is submitted | `slot_date`, `slot_window`, `is_same_day`, `delivery_fee` | Funnel step 4, where drop-off is expected |
| Order Confirmation Viewed | The confirmation page loads | `order_id`, `loyalty_member`, `holdout_group` | Survey trigger; its properties are the audience filter |

`delivery_fee` is $7.99 for carts under $50, otherwise free.

## Server events

Built in `app/analytics/events.py` and written to the outbox in the same transaction as the change they describe. Each carries the browser's device and session IDs, so it joins the shopper's profile, session and replay. The `insert_id` is stable, so retries never double-count.

| Event | Fires when | Properties | `insert_id` | Why |
| --- | --- | --- | --- | --- |
| Loyalty Account Created | A shopper joins | `signup_source` (`checkout` or `header`) | `loyalty-account-created-<customer id>` | Merges anonymous browsing into the profile |
| Signed In | A member logs in | `method` | `signed-in-<uuid>` | Links a new device to the profile |
| Order Completed | An order commits | `order_id`, `revenue`, `item_count`, `delivery_fee`, `discount_id`, `discount_amount`, `is_first_order` | `order-completed-<order id>` | Funnel step 5; revenue source of truth, immune to ad blockers |
| Segments Updated | A member's segments change | `segments`, `segments_added`, `segments_removed` | `segments-updated-<uuid>` | Audit trail of segment changes |
| Discount Issued | The survey reward is claimed | `discount_id`, `category`, `percent_off`, `source` | `discount-issued-<discount id>` | Reward measurement |
| Discount Redeemed | A reward is used on an order | `discount_id`, `order_id`, `amount_off` | `discount-redeemed-<discount id>` | Did the reward bring them back? |

`Order Completed` also sets Amplitude's `revenue` field, so revenue charts need no custom metric.

## User properties

Set from the server with Identify.

| Property | Example | Set when | Why |
| --- | --- | --- | --- |
| `loyalty_member` | `true` | Sign-up | Members vs guests in every chart |
| `holdout_group` | `false` | Sign-up (10% at random are `true`) | Control group that never sees the survey |
| `signup_date` | `2026-12-03` | Sign-up, once | Cohorts by tenure |
| `segments` | `["organic_buyer"]` | After each order, and nightly when they change | Targeting and breakdowns ([SEGMENTS.md](SEGMENTS.md)) |
| `top_affinity` | `organic_buyer` | Same | Picks the reward category |
| `orders_30d` | `3` | After each order, and when segments change | Order frequency without a formula |

## Tracked automatically

- **Autocapture:** sessions and page views only. Clicks, forms, downloads, attribution, network and web vitals are off to keep the taxonomy clean.
- **Guides and Surveys:** Amplitude's own events, including `[Guides-Surveys] Survey Submitted` with the answer. Not duplicated.
- **Session Replay:** `[Amplitude] Replay Captured` and the replay ID on session events.

## Funnel

**Main funnel:** (Product Searched **or** Product List Viewed) → Cart Item Added → Checkout Started → Delivery Slot Selected → Order Completed, in order, within one hour, per user.

**Sign-up gate funnel:** Checkout Started where `is_member` is false → Loyalty Account Created → Delivery Slot Selected. It isolates guests who stop at sign-up from the delivery-slot drop-off.
