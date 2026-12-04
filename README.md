# PantryRun

A small grocery delivery web app instrumented end to end with Amplitude. Shoppers browse anonymously, join the PantryRun Perks loyalty program at checkout, pick a delivery slot and order. Members get a post-checkout survey that rewards them with a next-order discount.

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

To try it by hand, sign up with any `@example.test` email and pay with `4242 4242 4242 4242`, any expiry and CVC.

Hosted demo: https://pantryrun-demo.fly.dev (same container on Fly.io, see [DEPLOY.md](docs/DEPLOY.md)).

## How it's built

One FastAPI process with server-rendered pages and plain HTML forms, SQLite, and a background dispatcher that sends server events to Amplitude from an outbox table. Details: [ARCHITECTURE.md](docs/ARCHITECTURE.md); tables: [DATABASE.md](docs/DATABASE.md).

## Tracking plan

What a shopper **sees or attempts** is tracked in the browser. What the business **records as true** (accounts, orders, money, segments, rewards) is tracked from the server after the database commit.

| Browser | Server |
| --- | --- |
| Product Searched, Product List Viewed, Cart Item Added, Checkout Started, Delivery Slot Selected, Order Confirmation Viewed | Loyalty Account Created, Signed In, Order Completed, Segments Updated, Discount Issued, Discount Redeemed |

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
| Survey | [Post-checkout reward survey](https://app.amplitude.com/guides-surveys/morning-waterfall-820600/surveys/922127/114262) | [SURVEY.md](docs/SURVEY.md) |
| Session replay | [Delivery-slot drop-off](https://app.amplitude.com/analytics/morning-waterfall-820600/session-replay/project/922127/search/replay?sessionReplayId=773f5fd8-c6e2-426e-bff8-37f3db4f9b45%2F1796333211329) | [SESSION_REPLAY.md](docs/SESSION_REPLAY.md) |

## Trade-offs and shortcuts

- **Fake payments.** Only the public test card is accepted; card details are never stored or logged.
- **SQLite, no migrations.** Enough for one process. After a model change, delete `pantryrun.db` and run `make seed`.
- **Segments computed in the app**, to keep the server-side logic visible ([SEGMENTS.md](docs/SEGMENTS.md)).
- **Survey callback limitation.** The survey's callback can't read the chosen answer, so the reward follows the member's segment, not their answer.
- **A planted flaw.** The delivery page leads with full same-day slots and hides the next open slot and the fee below the fold, to demonstrate a Session Replay investigation.
- **Simulated data.** Traffic comes from `scripts/simulate_shoppers.py` (five personas, real headless Chromium). Rates illustrate the method, not real behaviour.
- **Plain forms, no front-end framework**, so all browser tracking lives in one file, `app/static/js/analytics.js`.
- **Guides and Surveys load timing.** The project's survey script starts itself after 500 ms unless the analytics plugin starts it first. On a slow connection it could start without the analytics link; check this first if the survey ever fails to trigger.
