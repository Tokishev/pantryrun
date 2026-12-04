# Architecture

PantryRun is one FastAPI process: server-rendered Jinja2 pages, plain HTML forms, SQLite through SQLAlchemy 2, and a background task that sends server events to Amplitude. It's the smallest design that is still correct about analytics, and every part of it can be explained line by line.

## The pieces

```text
 Browser                                    PantryRun (one process)                 Amplitude
 ───────                                    ───────────────────────                 ─────────
 Pages + forms ──── form posts ──────────►  routes/  (shop, account, checkout,
   │  (hidden amp_device_id,                         rewards)
   │   amp_session_id, csrf_token)              │
   │                                            ▼
   │                                        services/  (cart, orders, segments,
   │                                                    discounts)
   │                                            │  one transaction:
   │                                            ▼  business rows + outbox rows
   │                                        SQLite  ── analytics_outbox ──┐
   │                                                                      │
   │                                        analytics/dispatcher.py ◄─────┘
   │                                          every 2 s, Python SDK  ─────────────►  HTTP API
   │
   └── analytics.js: Browser SDK (Unified Script), Session Replay,
       Guides and Surveys ───────────────────────────────────────────────────────►  Browser events,
                                                                                    replays, surveys
```

| Area | Files | Job |
| --- | --- | --- |
| App setup | `app/main.py`, `app/config.py`, `app/db.py` | Middleware, CSRF check, startup and shutdown of the dispatcher; settings from env vars; engine from `DATABASE_URL` (SQLite gets WAL mode and foreign keys) |
| Accounts | `app/auth.py`, `app/routes/account.py` | Argon2 passwords, signed session cookie (HttpOnly, SameSite=Lax), one CSRF token per session, loyalty IDs, holdout assignment |
| Shopping | `app/routes/shop.py`, `app/routes/checkout.py`, `app/services/cart.py`, `app/services/orders.py` | Search, cart, checkout gate, delivery slots, fake payment, idempotent order placement |
| Loyalty | `app/services/segments.py`, `app/services/discounts.py`, `app/routes/rewards.py` | Segment rules, survey rewards, the claim API |
| Server analytics | `app/analytics/` | `context.py` reads the browser's IDs, `events.py` builds events, `outbox.py` stores them, `dispatcher.py` sends them |
| Browser analytics | `app/static/js/analytics.js`, `app/templates/base.html` | The only browser tracking file; the script tags |
| Jobs | `scripts/seed.py`, `scripts/recompute_segments.py`, `scripts/simulate_shoppers.py` | Catalog and slots, the nightly segment job, simulated shoppers |

## Request flows

### Anonymous browsing

The browser SDK creates a device ID and session ID and tracks `Product Searched` and `Cart Item Added`. The cart is keyed to a random ID in the server session cookie, not to a user, so it survives sign-up.

### Sign-up at checkout

1. The checkout gate sends a shopper without an account to sign up.
2. `analytics.js` has added hidden `amp_device_id` and `amp_session_id` fields to the form.
3. The server creates the customer and loyalty ID, then, in the same transaction, writes two outbox rows: an Identify (`loyalty_member`, `holdout_group`, `signup_date`) and `Loyalty Account Created`. Both carry the user ID and the browser's device ID, which merges the anonymous history into the profile.
4. The next page renders `data-user-id` on `<body>`, and `analytics.js` initialises the SDK with that user ID.

### Placing an order

1. The payment form posts the checkout token (one per cart), the browser IDs and the test card.
2. `place_order()` returns the existing order if the token was already used. Otherwise, in one transaction, it inserts the order and items, books the slot, empties the cart, redeems any applicable reward, re-scores the customer's segments, and writes the outbox rows in this order: an Identify (segments, `top_affinity`, `orders_30d`), `Order Completed`, `Discount Redeemed` when a reward was used, and `Segments Updated` when the segments changed. The Identify goes first so `Order Completed` already carries the up-to-date segments in Amplitude.
3. The response redirects to the confirmation page (post, redirect, get), so a refresh can't resubmit.
4. The confirmation page tracks `Order Confirmation Viewed` in the browser, which is what the survey listens for.

### Claiming the survey reward

The survey's thank-you button runs the `claim_reward` callback in `analytics.js`, which posts to `/api/rewards/claim` with the CSRF token and the device and session IDs as headers. The server issues at most one reward per customer per 30 days and enqueues `Discount Issued`.

## The outbox

| Status | Meaning |
| --- | --- |
| `pending` | Waiting to be sent, from `next_attempt_at` onwards |
| `sending` | Handed to the Python SDK; waiting for its callback |
| `sent` | Amplitude returned 200 |
| `failed` | 10 failed attempts; logged and left for a person to look at |

Each pass of the dispatcher marks due rows `sending`, commits, then hands them to the SDK. The SDK's client-level callback reports each result: 200 marks the row `sent`; anything else puts it back to `pending` with back-off (2, 4, 8 … seconds, capped at 5 minutes). A row that gets no callback within 5 minutes, or is left `sending` by a restart, goes back to `pending`. Every attempt reuses the row's `insert_id` and `device_id`, and Amplitude drops duplicates with the same pair within 7 days. Events are sent with the time they happened, not the time they were sent.

### What can go wrong

| Failure | What happens |
| --- | --- |
| The app crashes right after a commit | The outbox rows are on disk and go out after restart |
| Amplitude is down or throttling | Rows retry with the same `insert_id`; no duplicates |
| A shopper double-clicks "Place order" | The checkout token returns the existing order; no second event |
| An ad blocker stops the browser SDK | Browser events and replays are lost for that shopper; orders, revenue and other server events are still recorded |
| The segment refresh fails | Checkout is unaffected; the nightly job re-scores everyone |

## Browser setup

`base.html` loads Amplitude's Unified Script and the project's Guides and Surveys script without `async`, then `analytics.js`, which:

- adds the Session Replay plugin (sample rate from `REPLAY_SAMPLE_RATE`) and the Guides and Surveys plugin, then calls `init()` once;
- keeps autocapture to sessions and page views;
- passes the server-confirmed user ID into `init()`, and calls `reset()` on the first page after logout;
- adds the device and session IDs to every POST form and fetch call;
- tracks the six browser events from `data-amp-*` attributes on pages, links and forms. A page event fires once per arrival, not on reload or when the shopper comes straight back to the same page;
- switches to `sendBeacon` and flushes when a page is hidden, so events tracked just before a form post aren't lost.

Session Replay masks all inputs by default. Templates add `amp-block` to the card fields, `amp-mask` to the delivery address and reward codes, and `amp-unmask` to the search box.

## How it scales

```text
 Today                         More instances          More events / services        Richer data
 ─────                         ──────────────          ──────────────────────        ───────────
 one process          ──►      Postgres + migrations   outbox → queue consumer  ──►  segments in the warehouse,
 SQLite + outbox               (DATABASE_URL)          (Redis + RQ or managed)       synced to Amplitude;
 in-app segments                                       same events.py builders       cohorts back to the CRM
```

| Trigger | Change | What stays the same |
| --- | --- | --- |
| More than one app instance, or data must survive redeploys | Point `DATABASE_URL` at Postgres and add schema migrations | Models, services, outbox logic |
| High event volume, or several services sending events | Replace the dispatcher loop with a queue consumer; the outbox becomes the producer | Event builders, `insert_id` deduplication |
| Segments need full purchase history or other channels | Move `compute_segments()` into a warehouse job, sync results to Amplitude as user properties, and send cohorts back to the CRM | Segment names and user properties, so charts and survey targeting keep working |
| A richer web front end or mobile apps | Split a JSON API from the UI; the new clients use Amplitude's client SDKs with the same tracking plan | Server events, identity rules, tracking plan |
| Replay volume grows | Lower the sample rate through remote settings; raise it on pages under investigation | Privacy settings |

## Local development notes

- Tests use an in-memory SQLite database and a fake Amplitude client that behaves like the real one (it deep-copies events and calls the client-level callback), so CI never sends events.
- There are no migrations yet. After a model change, delete `pantryrun.db` and run `make seed`.
- On the Windows machine this was built on, uvicorn's `--reload` noticed changes but didn't restart. Restart the server after Python changes.
