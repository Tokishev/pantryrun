# Tracking plan

Twelve custom events and six user properties: enough to show where shoppers drop off, trigger the post-checkout survey and measure its reward, and nothing more.

**Naming:** events are Object + past-tense verb in Title Case (`Cart Item Added`); properties are snake_case. Money is in dollars as a number (`3.99`).

**Client or server:** what a shopper sees or attempts is tracked in the browser. What the business records as true (accounts, orders, money, segments, rewards) is tracked from the server, after the database commit, through the outbox.

**On every event:** `env` (`local` or `demo`), added by one enrichment plugin in the browser (`analytics.js`) and one on the server (`EnvPlugin` in `dispatcher.py`), so hosted-demo traffic can be filtered apart. Identify events don't carry it.

**Never sent:** email, name, address, phone or card details. The user ID is the loyalty ID (`pr_` plus 12 hex characters).

## Browser events

Tracked in `app/static/js/analytics.js`. Pages supply properties through `data-amp-props`.

| Event | Fires when | Properties | Why |
| --- | --- | --- | --- |
| Product Searched | A shopper arrives at search results for a term (not on reload, and not when returning to the page after adding to cart) | `search_term`, `results_count` | Funnel step 1 (with Product List Viewed); zero-result searches show catalog gaps |
| Product List Viewed | A shopper arrives at a category or the full product list (same rule) | `category` (a category name or `all`), `results_count` | Funnel step 1 for shoppers who browse instead of searching |
| Cart Item Added | An "Add to cart" form is submitted | `product_id`, `category`, `brand`, `price`, `is_organic`, `source` (`search` or `browse`) | Funnel step 2; product affinity |
| Checkout Started | The Checkout button in the cart is clicked, before the sign-up gate | `cart_value`, `item_count`, `is_member` | Funnel step 3. Firing before the gate means guests who stop at sign-up count as starting checkout, so the cost of requiring an account is visible. |
| Delivery Slot Selected | An open delivery slot is submitted | `slot_date`, `slot_window`, `is_same_day`, `delivery_fee` | Funnel step 4, where drop-off is expected |
| Order Confirmation Viewed | The order confirmation page loads | `order_id`, `loyalty_member`, `holdout_group` | The survey's trigger; its properties are the audience filter |

`delivery_fee` is the fee for the current cart ($7.99 under $50, otherwise free).

## Server events

Built in `app/analytics/events.py`, stored by `app/analytics/outbox.py` in the same transaction as the change they describe, and sent by `app/analytics/dispatcher.py`. Each carries the browser's device ID and session ID when the request had them, so it joins the shopper's profile, session and replay.

| Event | Fires when | Properties | `insert_id` | Why |
| --- | --- | --- | --- | --- |
| Loyalty Account Created | A shopper joins PantryRun Perks | `signup_source` (`checkout` or `header`) | `loyalty-account-created-<customer id>` | Merges anonymous browsing into the profile; acquisition |
| Signed In | A member logs in | `method` (`password`) | `signed-in-<uuid>` | Links a new device to an existing profile |
| Order Completed | An order commits | `order_id`, `revenue`, `item_count`, `delivery_fee`, `discount_id`, `discount_amount`, `is_first_order` | `order-completed-<order id>` | Funnel step 5; source of truth for revenue, immune to ad blockers and closed tabs |
| Segments Updated | A member's segments change | `segments`, `segments_added`, `segments_removed` | `segments-updated-<uuid>` | Audit trail of segment changes |
| Discount Issued | The survey's reward button issues a reward | `discount_id`, `category`, `percent_off`, `source` | `discount-issued-<discount id>` | Reward measurement |
| Discount Redeemed | A reward is used on an order | `discount_id`, `order_id`, `amount_off` | `discount-redeemed-<discount id>` | Did the reward bring them back? |

`Order Completed` also sets Amplitude's `revenue` field to the order total, so revenue charts work without a custom metric.

## User properties

Set from the server with Identify.

| Property | Example | Set when | Why |
| --- | --- | --- | --- |
| `loyalty_member` | `true` | Sign-up | Splits members from guests in every chart |
| `holdout_group` | `false` | Sign-up (10% at random are `true`) | Control group that never sees the survey |
| `signup_date` | `2026-12-03` | Sign-up, set once | Cohorts by tenure |
| `segments` | `["organic_buyer", "store_brand_buyer"]` | After each order, and nightly when they change | Targeting and breakdowns |
| `top_affinity` | `organic_buyer` | Same | Picks the reward category |
| `orders_30d` | `3` | After each order, and when segments change | Order frequency without a formula |

The segment rules are in [SEGMENTS.md](SEGMENTS.md).

## Tracked automatically

- **Browser SDK autocapture:** session start and end, and page views. Click, form, file download, attribution, network and web-vitals autocapture are off to keep the taxonomy clean. (Amplitude's remote settings can override these per feature.)
- **Guides and Surveys:** Amplitude records the survey's own events, including `[Guides-Surveys] Survey Submitted` with the answer in its `Survey Response` property. PantryRun doesn't duplicate them.
- **Session Replay:** `[Amplitude] Replay Captured` and the replay ID on session events.

## Funnel

**Main funnel:** (Product Searched **or** Product List Viewed) → Cart Item Added → Checkout Started → Delivery Slot Selected → Order Completed, in that order, within one hour, counted per user.

**Sign-up gate funnel:** Checkout Started where `is_member` is false → Loyalty Account Created → Delivery Slot Selected. This isolates how many guests stop when asked to join, separately from the delivery-slot drop-off.

**Changed after the first simulated run (3 Dec 2026):** `Product Searched` no longer re-fires when a shopper returns to the results after adding to cart, `Product List Viewed` was added, and `Checkout Started` moved from the checkout review page (members only) to the cart's Checkout button. The numbers in [INVESTIGATION.md](INVESTIGATION.md) from that first run use the earlier definitions.
