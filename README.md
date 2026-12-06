# PantryRun

A small grocery delivery web app instrumented end to end with Amplitude. Shoppers browse and check out as guests or as PantryRun Perks members, pick a delivery slot and order. Every member order earns a reward matched to its basket (10% off organic produce, free delivery, and so on). Members also rate the order from 1 to 5 stars in an Amplitude survey: 1 star asks what went wrong, 5 stars earns a second reward, 10% off the next order. Guest orders join the shopper's profile if they sign up afterwards.

![PantryRun search results](docs/screenshot.png)

All products, accounts, addresses, payments and traffic are fake.

## Run it

Needs Python 3.12, [uv](https://docs.astral.sh/uv/) and GNU Make.

```
cp .env.example .env      # set AMPLITUDE_API_KEY and SESSION_SECRET
make setup                # pinned dependencies and Playwright's Chromium
make seed                 # catalog and the next week of delivery slots
make run                  # http://localhost:8000
make simulate             # optional: 60 simulated shoppers (needs `make run`)
make test                 # ruff and pytest; tests never send events
```

On Windows PowerShell, use `Copy-Item .env.example .env` for the first line.

- `AMPLITUDE_API_KEY`: the project's API key. Leave it empty to run without analytics; server events then wait unsent in the outbox.
- `SESSION_SECRET`: any long random string, e.g. `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Required.
- Optional: `DATABASE_URL` (default `sqlite:///./pantryrun.db`), `REPLAY_SAMPLE_RATE` (`1.0`), `APP_ENV` (`local`, sent as `env` on every event), `HTTPS_ONLY` (`false`).

To try it by hand, sign up with any `@example.test` email. The payment page comes pre-filled with a made-up address and a random public test card, so placing an order is one click.

Hosted demo: https://pantryrun-demo.fly.dev (same container on Fly.io, see [DEPLOY.md](docs/DEPLOY.md)).

## How it's built

One FastAPI process with server-rendered pages and plain HTML forms, SQLite, and a background dispatcher that sends server events to Amplitude from an outbox table. Details: [ARCHITECTURE.md](docs/ARCHITECTURE.md); tables: [DATABASE.md](docs/DATABASE.md).

## Tracking plan

What a shopper **sees or attempts** is tracked in the browser. What the business **records as true** (accounts, orders, money, segments, rewards) is tracked from the server after the database commit.

| Browser | Server |
| --- | --- |
| Product Searched, Product List Viewed, Cart Item Added, Checkout Started, Delivery Options Viewed, Delivery Slot Selected, Order Confirmation Viewed | Loyalty Account Created, Signed In, Order Completed, Segments Updated, Discount Issued, Discount Redeemed |

User properties, set from the server: `loyalty_member`, `holdout_group`, `signup_date`, `segments`, `top_affinity`, `orders_30d`. Full plan with properties and reasons: [TRACKING_PLAN.md](docs/TRACKING_PLAN.md).

## Identity

- The browser SDK creates the device and session IDs. Every form post and fetch carries them to the server, which puts them on server events.
- The user ID is the loyalty ID (`pr_` plus 12 hex characters), created at sign-up and never derived from the email.
- `Loyalty Account Created` carries both the user ID and the anonymous device ID, which merges earlier browsing into the member's profile.
- Logout calls `reset()`, so the next person on a shared device starts fresh.

## Amplitude

| What | Link | Write-up |
| --- | --- | --- |
| Dashboard | [Where do shoppers drop off, and does the reward bring them back?](https://app.amplitude.com/analytics/morning-waterfall-820600/dashboard/a1mzz870) | [INVESTIGATION.md](docs/INVESTIGATION.md) |
| Survey | [Post-order star rating](https://app.amplitude.com/guides-surveys/morning-waterfall-820600/surveys/922127/114453) (test mode, see below) | [SURVEY.md](docs/SURVEY.md) |
| Session replay | [Delivery-slot drop-off](https://app.amplitude.com/analytics/morning-waterfall-820600/session-replay/project/922127/search/replay?sessionReplayId=773f5fd8-c6e2-426e-bff8-37f3db4f9b45%2F1796333211329) | [SESSION_REPLAY.md](docs/SESSION_REPLAY.md) |

## Trade-offs and shortcuts

- **Fake payments.** Only public test card numbers are accepted, and the form is pre-filled with one; card details are never stored or logged.
- **SQLite, no migration tool.** Enough for one process. `upgrade()` in `app/db.py` brings an older database (the demo's volume) up to date at startup; with Postgres this becomes Alembic.
- **Segments computed in the app**, to keep the server-side logic visible ([SEGMENTS.md](docs/SEGMENTS.md)).
- **Guest checkout.** Anyone can order without an account; guests earn no reward. Their events carry the browser's device ID, and Order Completed has `is_member` = false. If they join on the same device, Amplitude merges those events into the member's profile and the app attaches the guest orders to the account. A guest who joins on another device stays unmatched; matching by email would need a stored email on guest orders, which the app avoids.
- **Two rewards, kept apart.** The basket reward comes with every member order, so it rewards buying; the survey reward comes only with 5 stars, so it rewards the rating. Each has its own code and `source` (`basket` or `survey`) on Discount Issued, so the survey's effect can be measured without the basket reward muddying it. The basket reward follows what that one order leans towards, not the 30-day segments, so a first order already gets a matched reward.
- **The server trusts the 5-star claim.** Survey answers go to Amplitude, not the app, so the server can't check the rating behind a claim. In production it would confirm the rating first (see [SURVEY.md](docs/SURVEY.md#how-the-reward-works)).
- **The survey runs in test mode, not published.** The Amplitude project is on the free Starter plan, and publishing a survey asks for an upgrade to Plus. In test mode the survey works fully, but only for browsers listed as testers (by Amplitude device ID), so it is shown live in the demo walkthrough rather than to every visitor. Publishing it is one click once the plan allows ([SURVEY.md](docs/SURVEY.md#test-mode-not-published)).
- **Rewards never apply on their own.** The member picks one code from the **Discount code** drop-down at checkout, which lists every unused reward of both kinds; one reward per order.
- **Same-day slots are always full.** The seed books every same-day slot. The delivery page used to lead with them in tall buttons and push open slots below the fold (the flaw in the Session Replay investigation); it now shows every day the same way, with today's full slots greyed out.
- **Simulated data.** Traffic comes from `scripts/simulate_shoppers.py` (five personas, real headless Chromium). Rates illustrate the method, not real behaviour.
- **Plain forms, no front-end framework**, so all browser tracking lives in one file, `app/static/js/analytics.js`.
- **Guides and Surveys load timing.** The project's survey script starts itself after 500 ms unless the analytics plugin starts it first. On a slow connection it could start without the analytics link; check this first if the survey ever fails to trigger.
