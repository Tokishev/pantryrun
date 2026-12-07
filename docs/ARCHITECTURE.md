# Architecture

One FastAPI process: server-rendered Jinja2 pages, plain HTML forms, SQLite through SQLAlchemy 2 ([tables](DATABASE.md)), and a background task that sends server events to Amplitude. The smallest design that is still correct about analytics.

## The pieces

Data reaches Amplitude by two separate paths:

- **Left, server path:** what the business records as true (sign-ups, orders, rewards). It's saved to the database together with the change it describes, then sent in the background, so nothing is lost if Amplitude or the app goes down.
- **Right, browser path:** what the shopper sees and does (searches, cart, delivery slots), plus session replays and survey answers.

```mermaid
%%{init: {"themeVariables": {"fontSize": "20px"}, "flowchart": {"nodeSpacing": 60, "rankSpacing": 70}}}%%
flowchart TB
    subgraph browser["Shopper's browser"]
        direction LR
        pages["Pages/Forms (Jinja2)"]
        ajs["Tracking script (analytics.js)"]
    end

    subgraph server["PantryRun server (FastAPI)"]
        routes["Routes (shop, account, checkout, rewards)"]
        services["Business logic (cart, orders, segments, rewards)"]
    end

    subgraph db["Database (SQLite)"]
        direction LR
        tables[("Orders, carts, members")]
        outbox[("Outbox (events to send)")]
    end

    sender["Event sender (background task, every 2 s)"]

    subgraph amp["Amplitude"]
        direction LR
        serverEvents["Server events (orders, sign-ups, rewards)"]
        browserEvents["Browser events, replays, surveys"]
    end

    pages -- "Form posts" --> routes
    routes --> services
    services -- "Save" --> tables
    services -- "Same transaction" --> outbox
    outbox --> sender
    sender -- "Python SDK" --> serverEvents
    ajs -- "Browser SDK" --> browserEvents
```

| Area | Files | Job |
| --- | --- | --- |
| App setup | `app/main.py`, `app/config.py`, `app/db.py` | Middleware, CSRF, dispatcher start and stop; settings from env vars; SQLite with WAL and foreign keys |
| Accounts | `app/auth.py`, `app/routes/account.py` | Argon2 passwords, signed HttpOnly session cookie, CSRF token, loyalty IDs, holdout group |
| Shopping | `app/routes/shop.py`, `app/routes/checkout.py`, `app/services/cart.py`, `app/services/orders.py` | Search, cart, guest or member checkout, slots, fake payment, idempotent orders, the survey reward claim after a 5-star rating |
| Loyalty | `app/services/segments.py`, `app/services/discounts.py` | Segment rules; the basket reward every member order earns and the 10% reward for a 5-star rating |
| Server analytics | `app/analytics/` | `context.py` reads the browser's IDs, `events.py` builds events, `outbox.py` stores them, `dispatcher.py` sends them |
| Browser analytics | `app/static/js/analytics.js`, `app/templates/base.html` | The only browser tracking file; the script tags |
| Jobs | `scripts/` | Seed data, nightly segment job, simulated shoppers |

## Request flows

- **Anonymous browsing:** the browser SDK creates device and session IDs. The cart is keyed to the session cookie, not a user, so it survives sign-up.
- **Guest checkout:** guests order without an account. Order Completed has no user ID, only the browser's device ID. The order's ID is kept in the session; if the shopper then signs up or logs in, those orders are attached to the account and segments are recomputed.
- **Sign-up at checkout:** the form carries hidden `amp_device_id` and `amp_session_id`. In one transaction the server creates the customer and writes an Identify and `Loyalty Account Created`, both with the user ID and the browser's device ID, which merges the anonymous history. The next page passes the user ID to `init()`.
- **Placing an order:** a checkout token (one per cart) makes `place_order()` idempotent, and post-redirect-get stops a refresh resubmitting.
- **The reward:** see [SURVEY.md](SURVEY.md#how-the-reward-works).

### Placing an order, end to end

```mermaid
%%{init: {"themeVariables": {"fontSize": "18px"}}}%%
sequenceDiagram
    autonumber
    participant B as Browser
    participant A as PantryRun
    participant D as SQLite
    participant W as Dispatcher
    participant AMP as Amplitude

    B->>AMP: Delivery Slot Selected (Browser SDK)
    B->>A: POST /checkout/place<br/>checkout token · device and session IDs · CSRF
    A->>D: One transaction: order, items, slot, cart, reward, segments<br/>+ outbox: Identify, Order Completed, Discount Redeemed*, Discount Issued (basket)*, Segments Updated*
    A-->>B: Redirect to /orders/{id}
    B->>AMP: Order Confirmation Viewed, which triggers the survey
    loop Every 2 seconds
        W->>D: Due pending rows → sending
        W->>AMP: Send with the Python SDK
        AMP-->>W: 200 → sent · otherwise pending with back-off
    end
```

\* Only when a reward is used, the shopper is a member (basket reward), or segments change. The Identify goes first, so `Order Completed` already carries the new segments.

## The outbox

Rows move `pending` → `sending` → `sent`, or to `failed` after 10 attempts. Each dispatcher pass marks due rows `sending`, commits, and hands them to the SDK, whose callback marks 200 as `sent` and anything else back to `pending` with back-off (2, 4, 8 … seconds, capped at 5 minutes). Rows stuck in `sending` for 5 minutes, or after a restart, go back to `pending`. Retries reuse `insert_id` and `device_id`, so Amplitude drops duplicates, and events keep the time they happened.

| Failure | Result |
| --- | --- |
| Crash right after a commit | Rows are on disk and go out after restart |
| Amplitude down or throttling | Retries with the same `insert_id`; no duplicates |
| Double-clicked "Place order" | The checkout token returns the existing order; no second event |
| Ad blocker | Browser events and replays lost; orders, revenue and other server events still recorded |
| Segment refresh fails | Checkout unaffected; the nightly job re-scores everyone |

## Browser setup

`base.html` loads the Unified Script and the Guides and Surveys script, then `analytics.js`, which:

- adds the Session Replay and Guides and Surveys plugins, then calls `init()` once, with autocapture limited to sessions and page views;
- passes the server-confirmed user ID to `init()` and calls `reset()` after logout;
- adds the device and session IDs to every POST form and fetch call;
- tracks the browser events from `data-amp-*` attributes, once per page arrival;
- switches to `sendBeacon` when a page is hidden, so events before a form post aren't lost.

Masking is in [SESSION_REPLAY.md](SESSION_REPLAY.md#privacy-choices).
