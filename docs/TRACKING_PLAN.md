# Tracking plan

PantryRun tracks 13 events of its own and 6 user properties. The same plan is registered in Amplitude (Data > Events) with matching names, descriptions, categories and property types, so every chart is built on data that was planned and checked.

- **Naming:** events are an object and a past-tense verb, in Title Case (`Cart Item Added`). Properties are lower case with underscores (`search_term`). Money is a number in dollars (`3.99`).
- **Browser or server:** what a shopper sees or tries is tracked in the browser. What the business records as fact is tracked by the server, and only after it's saved in the database (through the outbox, see [ARCHITECTURE.md](ARCHITECTURE.md#the-outbox)).
- **On every event:** `env` (`local` or `demo`), so local and demo traffic can be told apart. It's added by a plugin in `analytics.js` and by `EnvPlugin` in `dispatcher.py`. Identify calls, which only update user properties, don't carry it.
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

- **Main funnel:** (Product Searched **or** Product List Viewed) → Cart Item Added → Checkout Started → Delivery Options Viewed → Delivery Slot Selected → Order Completed. Steps in this order, by the same shopper, within one hour.
- **Guests:** anyone can check out without an account. A guest's events carry only the browser's device ID, and their `Order Completed` has `is_member` = false. If they join afterwards on the same device (`Loyalty Account Created` with `signup_source` = `order_confirmation` or `checkout`), Amplitude merges that device's earlier events, guest order included, into the new member's profile, and the app moves the order onto their account.
- **Basket reward:** every member order records `Discount Issued` (`source` = `basket`) straight after `Order Completed`, matched to what was in the basket.
- **Rating and reward loop:** `Order Confirmation Viewed` (a member outside the holdout) → `[Guides-Surveys] Survey Submitted` (1–5 stars) → `Discount Issued` (`source` = `survey`, after 5 stars and a claim) → `Discount Redeemed` (when the member picks the code at checkout). 1-star answers include written feedback. Whether members come back is compared between the survey group and the holdout (`holdout_group`).

## Browser events

Tracked in `app/static/js/analytics.js`, from `data-amp-*` attributes in the page. Page events are sent once per visit to the page, not again on reload.

| Event | Category | Sent when | Properties (type) | Why |
| --- | --- | --- | --- | --- |
| Product Searched | Browse | Search results load | `search_term` (string), `results_count` (number) | Start of the funnel. Searches with no results show gaps in the catalog |
| Product List Viewed | Browse | A category or the full product list loads | `category` (string, or `all`), `results_count` (number) | Start of the funnel for shoppers who browse instead of searching |
| Cart Item Added | Browse | "Add to cart" is pressed | `product_id` (number), `category` (string), `brand` (string), `price` (number), `is_organic` (boolean), `source` (`search` or `browse`) | Funnel step; which products and categories shoppers prefer |
| Checkout Started | Checkout | The cart's Checkout button is pressed | `cart_value` (number), `item_count` (number), `is_member` (boolean) | Funnel step; compares members and guests |
| Delivery Options Viewed | Checkout | The delivery slot page loads | `same_day_available` (boolean), `delivery_fee` (number) | Tells leaving on the slot page apart from leaving earlier in checkout |
| Delivery Slot Selected | Checkout | An open slot is chosen | `slot_date` (string), `slot_window` (string), `is_same_day` (boolean), `delivery_fee` (number) | Funnel step |
| Order Confirmation Viewed | Checkout | The order confirmation page loads | `order_id` (number), `loyalty_member` (boolean), `holdout_group` (boolean) | Shows which shoppers reach the rating survey; also its trigger |

`delivery_fee` is $7.99 for carts under $50, and 0 otherwise.

## Server events

Built in `app/analytics/events.py` and saved to the outbox in the same transaction as the change they describe. Each carries the browser's device and session IDs, so it lands on the shopper's profile and in the same session and replay as their browser events. Each has a fixed `insert_id`, so if it's ever sent twice Amplitude keeps only one.

| Event | Category | Sent when | Properties (type) | `insert_id` | Why |
| --- | --- | --- | --- | --- | --- |
| Loyalty Account Created | Account | A shopper joins | `signup_source` (`checkout`, `order_confirmation` or `header`) | `loyalty-account-created-<customer id>` | Joins the shopper's anonymous browsing to their member profile |
| Signed In | Account | A member logs in | `method` (string) | `signed-in-<uuid>` | Links a new device to the member's profile |
| Order Completed | Checkout | An order is saved, by a guest or a member (a guest's has no user ID, only the browser's device ID) | `order_id` (number), `revenue` (number), `item_count` (number), `delivery_fee` (number), `discount_id` (number), `discount_amount` (number), `is_first_order` (boolean), `is_member` (boolean) | `order-completed-<order id>` | End of the funnel, and the source of truth for revenue. Ad blockers can't stop it |
| Discount Issued | Loyalty | A member's order is saved (`basket`), or a member rates an order 5 stars and presses "Claim 10% off" (`survey`). At most one of each per order | `discount_id` (number), `order_id` (number), `category` (string: the segment it matches, or `general`), `percent_off` (number; 0 for a free item or free delivery), `source` (`basket` or `survey`) | `discount-issued-<discount id>` | Which rewards orders earn, and how many 5-star ratings turn into a reward |
| Discount Redeemed | Loyalty | An order is placed using a reward the member chose at checkout | `discount_id` (number), `order_id` (number), `amount_off` (number) | `discount-redeemed-<discount id>` | Whether rewards bring members back |
| Segments Updated | Loyalty | A member's segments change | `segments`, `segments_added`, `segments_removed` (lists of strings) | `segments-updated-<uuid>` | A history of how each member's segments changed |

`Order Completed` also fills in Amplitude's built-in revenue field (`$revenue`), so revenue charts work without a custom metric.

## User properties

Set by the server with Identify calls.

| Property | Type | Example | Set when | Why |
| --- | --- | --- | --- | --- |
| `loyalty_member` | boolean | `true` | Sign-up | Compares members and guests in any chart |
| `holdout_group` | boolean | `false` | Sign-up (10% of members, chosen at random, are `true`) | The comparison group that never sees the survey, so never gets the survey reward. They still get basket rewards |
| `signup_date` | string | `2026-12-03` | Sign-up, once | Groups members by how long they've been members |
| `segments` | list of strings | `["organic_buyer"]` | After each member order, when a guest's orders move to a new account, and nightly when they change | How the member shops now ([SEGMENTS.md](SEGMENTS.md)) |
| `top_affinity` | string | `organic_buyer` | Same as `segments` | The member's strongest segment this month |
| `orders_30d` | number | `3` | After each order, and when segments change | How often the member orders |

## Events Amplitude adds itself

These aren't part of the plan above, but they appear in the project:

- **Automatic tracking:** only `[Amplitude] Start Session`, `End Session` and `Page Viewed`. Click, form, attribution, frustration, network and page-speed tracking are switched off in the code, and the project's remote autocapture settings are left on Default so the code decides. A few dozen `[Amplitude] Element Clicked` and form events still appear; they come from scripts outside the app, such as browser extensions.
- **Surveys:** `[Guides-Surveys] …` events. `Survey Submitted` is sent once per answer: the stars are in `Survey Response Number` (filter on the star question's `Question UUID`), and 1-star feedback is in `Survey Response String`. The app doesn't send its own copy. `Discount Declined`, retired on 6 December 2026, stays in Amplitude for older data.
- **Session Replay:** `[Amplitude] Replay Captured`, and `[Amplitude] Session Replay ID` on events.
