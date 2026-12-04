# PantryRun

PantryRun is a small grocery and last-mile delivery web app: shoppers browse and search anonymously, join the PantryRun Perks loyalty program at checkout, pick a delivery slot and place an order. It is instrumented end to end with Amplitude (browser and server events, identity merging, Session Replay, and a post-checkout survey that rewards members with a next-order discount).

![PantryRun search results](docs/screenshot.png)

All products, accounts, addresses, payments and traffic in this project are fake. The analytics data comes from simulated shoppers driven through a real browser (see [Simulated data](#trade-offs-and-shortcuts)).

## Run it

You need Python 3.12, [uv](https://docs.astral.sh/uv/) and GNU Make.

```
cp .env.example .env      # then set AMPLITUDE_API_KEY and SESSION_SECRET (below)
make setup                # install pinned dependencies and Playwright's Chromium
make seed                 # load the catalog and the next week of delivery slots
make run                  # http://localhost:8000
make simulate             # optional: 60 simulated shoppers (needs `make run` in another terminal)
```

On Windows PowerShell, use `Copy-Item .env.example .env` for the first line.

In `.env`:

- `AMPLITUDE_API_KEY`: your Amplitude project's API key. Leave it empty to run without analytics; server events then wait in the outbox, unsent.
- `SESSION_SECRET`: any long random string, for example from `python -c "import secrets; print(secrets.token_urlsafe(32))"`. The app refuses to start without it.
- `DATABASE_URL` (default `sqlite:///./pantryrun.db`), `REPLAY_SAMPLE_RATE` (default `1.0`), `APP_ENV` (default `local`, sent as `env` on every event) and `HTTPS_ONLY` (default `false`) are optional.

The hosted demo runs the same container on Fly.io: see [docs/DEPLOY.md](docs/DEPLOY.md).

Other commands: `make test` (ruff and pytest; tests never send events), `make segments` (the nightly segment job). Run `make seed` once a day before simulating: it adds the next day's slots and keeps today's same-day slots full.

To try the journey by hand, sign up with any `@example.test` email and pay with the test card `4242 4242 4242 4242`, any expiry and CVC.

## How it's built

One FastAPI process with server-rendered Jinja2 pages and plain HTML forms, SQLite through SQLAlchemy (Postgres is a `DATABASE_URL` change), and a background dispatcher that sends server events to Amplitude from an outbox table.

- The browser talks to Amplitude directly for what shoppers see and do.
- The server only talks to Amplitude through the outbox: an order and its `Order Completed` event are written in the same database transaction, so neither can exist without the other. The dispatcher sends rows every 2 seconds, retries failures with back-off, and reuses each event's `insert_id` so Amplitude drops duplicates.
- Checkout is idempotent (one checkout token per cart), so a double-clicked "Place order" creates one order and one event.

Each scaling step is a contained change: Postgres plus migrations for more than one instance, a queue consumer in place of the dispatcher loop for higher event volume, and a warehouse job in place of in-app segment rules. Details, request flows and failure handling: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Tracking plan

Twelve custom events and six user properties. The rule: what a shopper **sees or attempts** is tracked in the browser; what the business **records as true** (accounts, orders, money, segments, rewards) is tracked from the server after the database commit.

| Event | Source | Why it's there |
| --- | --- | --- |
| Product Searched | Browser | Funnel step 1; zero-result searches show catalog gaps |
| Product List Viewed | Browser | Funnel step 1 for shoppers who browse instead of searching |
| Cart Item Added | Browser | Funnel step 2; product affinity |
| Checkout Started | Browser | Funnel step 3, fired before the sign-up gate so its cost is visible |
| Delivery Slot Selected | Browser | Funnel step 4, the last-mile step |
| Order Confirmation Viewed | Browser | Survey trigger: Guides and Surveys only reacts to browser events |
| Loyalty Account Created | Server | Merges the anonymous browsing into the member profile |
| Signed In | Server | Links a new device to an existing member |
| Order Completed | Server | Funnel step 5 and the source of truth for revenue |
| Segments Updated | Server | When a member enters or leaves a segment |
| Discount Issued | Server | Survey reward issued |
| Discount Redeemed | Server | Survey reward used on a later order |

User properties, all set from the server: `loyalty_member`, `holdout_group`, `signup_date`, `segments`, `top_affinity`, `orders_30d`. Properties, naming and where each event fires: [docs/TRACKING_PLAN.md](docs/TRACKING_PLAN.md). Segment rules: [docs/SEGMENTS.md](docs/SEGMENTS.md).

## Identity

1. The browser SDK creates the device ID and session ID; the app never makes its own.
2. Every form post and fetch call carries them to the server, which copies them onto server events.
3. The user ID is the loyalty ID (`pr_` plus 12 hex characters), created at sign-up and never derived from the email.
4. `Loyalty Account Created` carries both the user ID and the anonymous device ID, which merges the shopper's earlier browsing into their profile.
5. After logout the browser calls `reset()`, so the next person on a shared device starts a fresh identity.

## Links

- Dashboard: [PantryRun: Where do shoppers drop off, and does the reward bring them back?](https://app.amplitude.com/analytics/morning-waterfall-820600/dashboard/a1mzz870)
- Survey: [PantryRun: post-checkout reward survey](https://app.amplitude.com/guides-surveys/morning-waterfall-820600/surveys/922127/114262): targeting, reasoning and measurement in [docs/SURVEY.md](docs/SURVEY.md)
- Session replay used in the investigation: [delivery-slot drop-off](https://app.amplitude.com/analytics/morning-waterfall-820600/session-replay/project/922127/search/replay?sessionReplayId=773f5fd8-c6e2-426e-bff8-37f3db4f9b45%2F1796333211329): setup, privacy choices, sample rate and findings in [docs/SESSION_REPLAY.md](docs/SESSION_REPLAY.md)
- Investigation write-up: [docs/INVESTIGATION.md](docs/INVESTIGATION.md)
- Survey and chart definitions exported from Amplitude: [docs/amplitude/](docs/amplitude/README.md)

## Trade-offs and shortcuts

- **Fake payments.** Only the public test card is accepted and card details are never stored or logged.
- **SQLite.** One file, no setup, enough for one process. Use Postgres through `DATABASE_URL` for anything shared. There are no schema migrations yet: after a model change, delete `pantryrun.db` and run `make seed`.
- **Segments computed in the app.** It keeps the server-side logic visible; a real grocer would compute them in the warehouse or a CDP and sync them to Amplitude.
- **Survey callback limitation.** The survey's "Run callback" button can't pass the chosen answer to the app, so the reward category comes from server-side segments while the stated preference lives in Amplitude's `Survey Response`.
- **A planted flaw.** The delivery slot page shows same-day slots first, all full, and puts the next open slot and the delivery fee below the fold. It exists to demonstrate a Session Replay investigation.
- **Simulated data.** Traffic comes from `scripts/simulate_shoppers.py` (five personas, real headless Chromium sessions). Conversion rates illustrate the method, not real behaviour, and the 10% holdout group is only a handful of people.
- **Plain forms.** No front-end framework or HTMX, so all browser tracking lives in one file, `app/static/js/analytics.js`.
- **Guides and Surveys load timing.** The project's Guides and Surveys script starts itself 500 ms after loading unless the analytics plugin has already started it. In testing the plugin won, but on a slow connection the script could start first without the analytics link. If the survey ever fails to trigger, check this first.
- **Auto-reload on Windows.** `make run` uses uvicorn's `--reload`, which didn't restart reliably on the Windows machine this was built on. Restart the server after Python changes.

## What I'd do next at scale

- Move to separate services with a queue between the app and Amplitude, so several services can emit events and failures stay isolated.
- Compute segments in the warehouse from full purchase history (including in-store), sync them to Amplitude as user properties, and send Amplitude cohorts back to the CRM.
- Sync a `Survey Response` cohort to the CRM so rewards can use both the stated preference and the behavioural segment.
- Lower the replay sample rate through remote settings and raise it temporarily on pages under investigation.
