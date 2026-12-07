# Tracking plan

13 custom events and 6 user properties. The same plan is registered in Amplitude (Data > Events), with the same names, descriptions, categories and property types, so charts are built on planned, typed data.

- **Naming:** events are Object + past-tense verb in Title Case (`Cart Item Added`); properties are snake_case; money is dollars as a number (`3.99`).
- **Browser or server:** what a shopper sees or tries is tracked in the browser. What the business records as true is tracked from the server, after the database commit, through the outbox.
- **On every event:** `env` (string: `local` or `demo`), added by an enrichment plugin in `analytics.js` and by `EnvPlugin` in `dispatcher.py`. Identify events don't carry it.
- **Never sent:** email, name, address, phone or card details.

## The journey it measures

```mermaid
flowchart LR
    A["Product Searched<br/>or Product List Viewed"] --> B[Cart Item Added] --> C[Checkout Started]
    C --> D[Delivery Options Viewed] --> E[Delivery Slot Selected] --> F[Order Completed]
    F --> H[Order Confirmation Viewed]
    F -- members --> J0["Discount Issued<br/>(basket)"] --> K
    H -- members --> I["Survey Submitted: 1-5 stars<br/>(Guides and Surveys)"]
    I -- 5 stars --> J["Discount Issued<br/>(survey)"] --> K[Discount Redeemed]
    H -. guests .-> G["Loyalty Account Created<br/>(the order joins the profile)"]
```

- **Main funnel:** (Product Searched **or** Product List Viewed) → Cart Item Added → Checkout Started → Delivery Options Viewed → Delivery Slot Selected → Order Completed. Ordered, within one hour, per user.
- **Guests:** anyone can check out without an account. A guest's events carry only the browser's device ID; Order Completed has `is_member` = false. If they join afterwards (Loyalty Account Created with `signup_source` = `order_confirmation` or `checkout`) on the same device, Amplitude merges that device's earlier events, guest order included, into the member's profile, and the app attaches the order to their account.
- **Basket reward:** every member order records Discount Issued (`source` = `basket`) right after Order Completed, matched to that basket.
- **Rating and reward loop:** Order Confirmation Viewed (member, not holdout) → `[Guides-Surveys] Survey Submitted` (1–5 stars) → Discount Issued (`source` = `survey`, 5 stars, claimed) → Discount Redeemed (chosen at checkout). 1-star answers carry written feedback. Second-order rate is compared by `holdout_group`.

## Browser events

Tracked in `app/static/js/analytics.js`, from `data-amp-*` attributes on the page. Page events fire once per arrival, not on reload.

| Event | Category | Fires when | Properties (type) | Why |
| --- | --- | --- | --- | --- |
| Product Searched | Browse | Search results load | `search_term` (string), `results_count` (number) | Funnel entry; zero-result searches show catalog gaps |
| Product List Viewed | Browse | A category or the full list loads | `category` (string, or `all`), `results_count` (number) | Funnel entry for shoppers who browse |
| Cart Item Added | Browse | "Add to cart" is submitted | `product_id` (number), `category` (string), `brand` (string), `price` (number), `is_organic` (boolean), `source` (`search` or `browse`) | Funnel step; product affinity |
| Checkout Started | Checkout | The cart's Checkout button is clicked | `cart_value` (number), `item_count` (number), `is_member` (boolean) | Funnel step; members vs guests |
| Delivery Options Viewed | Checkout | The delivery slot page loads | `same_day_available` (boolean), `delivery_fee` (number) | Separates leaving on the slot page from leaving earlier in checkout |
| Delivery Slot Selected | Checkout | An open slot is submitted | `slot_date` (string), `slot_window` (string), `is_same_day` (boolean), `delivery_fee` (number) | Funnel step |
| Order Confirmation Viewed | Checkout | The confirmation page loads | `order_id` (number), `loyalty_member` (boolean), `holdout_group` (boolean) | Members vs guests reaching the reward offer |

`delivery_fee` is $7.99 for carts under $50, otherwise 0.

## Server events

Built in `app/analytics/events.py` and written to the outbox in the same transaction as the change they describe. Each carries the browser's device and session IDs, so it joins the shopper's profile, session and replay. The `insert_id` is stable, so retries never double count.

| Event | Category | Fires when | Properties (type) | `insert_id` | Why |
| --- | --- | --- | --- | --- | --- |
| Loyalty Account Created | Account | A shopper joins | `signup_source` (`checkout`, `order_confirmation` or `header`) | `loyalty-account-created-<customer id>` | Merges anonymous browsing into the member's profile |
| Signed In | Account | A member logs in | `method` (string) | `signed-in-<uuid>` | Links a new device to the profile |
| Order Completed | Checkout | An order commits, guest or member (guests: no user ID, the browser's device ID) | `order_id` (number), `revenue` (number), `item_count` (number), `delivery_fee` (number), `discount_id` (number), `discount_amount` (number), `is_first_order` (boolean), `is_member` (boolean) | `order-completed-<order id>` | Funnel end; revenue source of truth, immune to ad blockers |
| Discount Issued | Loyalty | A member order commits (`basket`), or a member rates an order 5 stars and presses "Claim 10% off" (`survey`). At most one of each per order | `discount_id` (number), `order_id` (number), `category` (string: the segment it matches, or `general`), `percent_off` (number; 0 for a free item or free delivery), `source` (`basket` or `survey`) | `discount-issued-<discount id>` | Which rewards orders earn, and how many 5-star ratings turn into a reward |
| Discount Redeemed | Loyalty | An order is placed with a reward the member chose from the checkout drop-down | `discount_id` (number), `order_id` (number), `amount_off` (number) | `discount-redeemed-<discount id>` | Did the reward bring them back? |
| Segments Updated | Loyalty | A member's segments change | `segments`, `segments_added`, `segments_removed` (string arrays) | `segments-updated-<uuid>` | Audit trail of segment changes |

`Order Completed` also sets Amplitude's revenue field (`$revenue`), so revenue charts need no custom metric.

## User properties

Set from the server with Identify.

| Property | Type | Example | Set when | Why |
| --- | --- | --- | --- | --- |
| `loyalty_member` | boolean | `true` | Sign-up | Members vs guests in every chart |
| `holdout_group` | boolean | `false` | Sign-up (10% at random are `true`) | Control group that never sees the survey, so never gets the survey reward (basket rewards still apply) |
| `signup_date` | string | `2026-12-03` | Sign-up, once | Cohorts by tenure |
| `segments` | string array | `["organic_buyer"]` | After each member order, when guest orders join a new account, and nightly when they change | Who a member is now ([SEGMENTS.md](SEGMENTS.md)) |
| `top_affinity` | string | `organic_buyer` | Same | The member's strongest segment this month |
| `orders_30d` | number | `3` | After each order, and when segments change | Order frequency |

## Tracked by Amplitude, not in this plan

- **Autocapture:** `[Amplitude] Start Session`, `End Session` and `Page Viewed` only. Clicks, forms, attribution, frustration, network and web vitals are off in code, and the project's remote Autocapture settings are left on Default so the code decides. A few dozen `[Amplitude] Element Clicked` and form events still appear, from scripts outside the app (such as browser extensions); they aren't part of the plan.
- **Guides and Surveys:** `[Guides-Surveys] …` events. `Survey Submitted` fires once per answer: the stars are in `Survey Response Number` (filter on the star question's `Question UUID`), the 1-star feedback in `Survey Response String`. Not duplicated. `Discount Declined` (retired 6 December 2026) is kept in Amplitude for older data.
- **Session Replay:** `[Amplitude] Replay Captured`, and `[Amplitude] Session Replay ID` on events.
