# Architecture

PantryRun is a single Python web application. It builds every page on the server, takes input through ordinary HTML forms, and keeps its data in one SQLite database file ([tables](DATABASE.md)). Alongside the web app, a background task sends the server's analytics events to Amplitude.

It is deliberately the smallest design that still gets analytics right: no event is lost, counted twice, or sent for something that didn't happen.

Main libraries: FastAPI (web framework), Jinja2 (page templates), SQLAlchemy (database access), and Amplitude's Browser SDK and Python SDK.

## The parts

Analytics data reaches Amplitude by two separate routes:

- **From the server (left of the diagram):** facts the business records, such as sign-ups, orders and rewards. Each event is saved in the database together with the change it describes, then sent in the background. If Amplitude or the app goes down, the event waits and is sent later.
- **From the browser (right):** what the shopper sees and does, such as searches, the cart and delivery slots, plus session replays and survey answers.

```mermaid
%%{init: {"themeVariables": {"fontSize": "20px"}, "flowchart": {"nodeSpacing": 60, "rankSpacing": 70}}}%%
flowchart TB
    subgraph browser["Shopper's browser"]
        direction LR
        pages["Pages and forms"]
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

    pages -- "Form submissions" --> routes
    routes --> services
    services -- "Save" --> tables
    services -- "Same transaction" --> outbox
    outbox --> sender
    sender -- "Python SDK" --> serverEvents
    ajs -- "Browser SDK" --> browserEvents
```

## Where the code lives

| Area | Files | What it does |
| --- | --- | --- |
| Setup | `app/main.py`, `app/config.py`, `app/db.py` | Starts the app and the event sender, reads settings from environment variables, checks every form for a security token (CSRF protection), and opens the database |
| Accounts | `app/auth.py`, `app/routes/account.py` | Sign-up and login. Passwords are hashed with Argon2, and the login cookie is signed and can't be read by scripts. Creates each member's loyalty ID and puts 10% of members in the holdout group |
| Shopping | `app/routes/shop.py`, `app/routes/checkout.py`, `app/services/cart.py`, `app/services/orders.py` | Search, the cart, checkout as a guest or member, delivery slots, the fake payment, and placing each order exactly once. Also handles claiming the 5-star reward |
| Loyalty | `app/services/segments.py`, `app/services/discounts.py` | The segment rules, the basket reward every member order earns, and the 10% reward for a 5-star rating |
| Server analytics | `app/analytics/` | `context.py` reads the browser's IDs from each request, `events.py` builds the events, `outbox.py` saves them and `dispatcher.py` sends them |
| Browser analytics | `app/static/js/analytics.js`, `app/templates/base.html` | All browser tracking lives in this one script; `base.html` loads it on every page |
| Scripts | `scripts/` | Sample data, the nightly segment refresh, and the shopper simulator |

## How the main requests work

- **Browsing without an account:** Amplitude's Browser SDK gives the visitor a device ID and a session ID. The cart belongs to the browser session rather than to a person, so it survives signing up.
- **Ordering as a guest:** guests can order without an account. Their `Order Completed` event has no user ID, only the browser's device ID. The app remembers the order in the session; if the shopper then signs up or logs in, the order moves onto their account and their segments are recalculated.
- **Signing up at checkout:** the sign-up form carries the browser's device and session IDs in hidden fields. In one database transaction the server creates the member and saves two events for Amplitude, an Identify (user properties) and `Loyalty Account Created`. Both carry the new user ID and the device ID, which is what joins the shopper's anonymous browsing to their profile. The next page passes the user ID to the Browser SDK.
- **Placing an order:** each cart has a one-time checkout token, so a double click or a page refresh can't create a second order.
- **Claiming the 5-star reward:** see [SURVEY.md](SURVEY.md#how-the-reward-works).

### Placing an order, step by step

```mermaid
%%{init: {"themeVariables": {"fontSize": "18px"}}}%%
sequenceDiagram
    autonumber
    participant B as Browser
    participant A as PantryRun
    participant D as SQLite
    participant W as Event sender
    participant AMP as Amplitude

    B->>AMP: Delivery Slot Selected (Browser SDK)
    B->>A: POST /checkout/place<br/>checkout token · device and session IDs · security token
    A->>D: One transaction: order, items, slot, cart, reward, segments<br/>+ outbox: Identify, Order Completed, Discount Redeemed*, Discount Issued (basket)*, Segments Updated*
    A-->>B: Redirect to /orders/{id}
    B->>AMP: Order Confirmation Viewed, which triggers the survey
    loop Every 2 seconds
        W->>D: Pick up events that are due
        W->>AMP: Send with the Python SDK
        AMP-->>W: Accepted → sent · otherwise retry later
    end
```

\* Only when the order used a reward, when the shopper is a member (basket reward), or when their segments changed. The Identify is saved first, so `Order Completed` already carries the member's new segments.

## The outbox

Server events aren't sent to Amplitude straight away. They're first saved in a database table called the outbox, in the same transaction as the change they describe, so an event exists only if the change was saved. The event sender then delivers them:

- Each event moves from `pending` to `sending` to `sent`. After 10 failed attempts it's marked `failed`.
- Every 2 seconds the sender picks up the events that are due, marks them `sending` and hands them to Amplitude's Python SDK. An accepted event is marked `sent`. Anything else goes back to `pending` and waits longer before each retry (2, 4, 8 seconds and so on, up to 5 minutes).
- Events left in `sending` for 5 minutes, for example because the app restarted, go back to `pending`.
- A retry keeps the event's `insert_id`, which Amplitude uses to discard duplicates, and the time the event originally happened.

| If… | Then… |
| --- | --- |
| The app crashes just after saving an order | The events are already on disk and are sent after the restart |
| Amplitude is down or slowing requests | The sender keeps retrying with the same `insert_id`, so nothing is counted twice |
| A shopper double-clicks "Place order" | The checkout token returns the existing order, so there's no second order or event |
| The shopper uses an ad blocker | Browser events and replays are lost, but orders, revenue and the other server events are still recorded |
| Updating segments fails | Checkout still works; the nightly job recalculates everyone |

## In the browser

`base.html` loads Amplitude's script and its Guides and Surveys script, then `analytics.js`, which:

- adds the Session Replay and survey plugins and starts the SDK once. Automatic tracking is limited to sessions and page views; every other event is tracked on purpose;
- gives the SDK the member's user ID, as confirmed by the server, and resets the identity after logout;
- adds the device and session IDs to every form and background request sent to the server;
- tracks browser events from `data-amp-*` attributes in each page, once per visit to the page (not again on reload);
- switches to a sending method that survives leaving the page (`sendBeacon`) when the page is hidden, so events tracked just before a form submission aren't lost.

What Session Replay hides is described in [SESSION_REPLAY.md](SESSION_REPLAY.md#privacy-choices).
