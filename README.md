# PantryRun

A small grocery delivery web app instrumented end to end with Amplitude. Shoppers browse, add to cart and check out as guests or as PantryRun Perks members, pick a delivery slot and order. Every member order earns a reward matched to its basket (10% off organic produce, free delivery, and so on). After an order, members rate it from 1 to 5 stars in an Amplitude survey: 1 star asks what went wrong, 5 stars earns a second reward, 10% off the next order. A guest who joins afterwards keeps their guest order on their new profile.

![PantryRun search results](docs/screenshot.png)

All products, accounts, addresses, payments and traffic are fake.

**Live demo:** https://pantryrun-demo.fly.dev. Sign up with any `@example.test` email. The payment page comes pre-filled with a made-up address and a public test card, so an order is one click.

## Run it locally

Needs Python 3.12, [uv](https://docs.astral.sh/uv/) and GNU Make.

```
git clone https://github.com/Tokishev/pantryrun.git && cd pantryrun
cp .env.example .env      # set SESSION_SECRET, and AMPLITUDE_API_KEY to send events
make setup                # pinned dependencies and Playwright's Chromium
make seed                 # catalog and the next week of delivery slots
make run                  # http://localhost:8000
make test                 # lint, format check and pytest; tests never send events
make simulate             # optional: 60 simulated shoppers (needs `make run`)
```

On Windows PowerShell, use `Copy-Item .env.example .env` for the second line.

| Variable | Required | Meaning |
| --- | --- | --- |
| `SESSION_SECRET` | Yes | Any long random string: `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `AMPLITUDE_API_KEY` | No | The Amplitude project's API key. Empty runs the app without analytics; server events wait unsent in the outbox. |
| `DATABASE_URL` | No | Default `sqlite:///./pantryrun.db` |
| `REPLAY_SAMPLE_RATE` | No | Share of sessions Session Replay records. Default `1.0` |
| `APP_ENV` | No | Sent as `env` on every event. Default `local` |
| `HTTPS_ONLY` | No | `true` behind HTTPS, so the session cookie is `Secure`. Default `false` |

## How it's built

One FastAPI process with server-rendered pages and plain HTML forms, SQLite, and a background sender that delivers server events to Amplitude from an outbox table. The demo runs the same container on Fly.io.

| Doc | What's in it |
| --- | --- |
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, request flows, the outbox and its failure modes |
| [DATABASE.md](docs/DATABASE.md) | Tables, what reaches Amplitude and what never does |
| [TRACKING_PLAN.md](docs/TRACKING_PLAN.md) | Every event and user property, with types and reasons |
| [SEGMENTS.md](docs/SEGMENTS.md) | Loyalty segment rules and the basket reward |
| [SURVEY.md](docs/SURVEY.md) | The 1-5 star survey, its targeting, holdout and reward |
| [SESSION_REPLAY.md](docs/SESSION_REPLAY.md) | Replay setup, privacy masking, sample rate, a worked replay |
| [INVESTIGATION.md](docs/INVESTIGATION.md) | The analysis: where shoppers drop off and whether the reward works |
| [DEPLOY.md](docs/DEPLOY.md) | The hosted demo on Fly.io |

## Tracking plan

What a shopper **sees or attempts** is tracked in the browser. What the business **records as true** (accounts, orders, money, segments, rewards) is tracked from the server after the database commit.

| Browser | Server |
| --- | --- |
| Product Searched, Product List Viewed, Cart Item Added, Checkout Started, Delivery Options Viewed, Delivery Slot Selected, Order Confirmation Viewed | Loyalty Account Created, Signed In, Order Completed, Segments Updated, Discount Issued, Discount Redeemed |

User properties, set from the server: `loyalty_member`, `holdout_group`, `signup_date`, `segments`, `top_affinity`, `orders_30d`.

## Identity

- The browser SDK creates the device and session IDs. Every form post and fetch carries them to the server, which puts them on server events, so both streams land in one session and one replay.
- The user ID is the loyalty ID (`pr_` plus 12 hex characters), created at sign-up and never derived from the email.
- `Loyalty Account Created` carries both the user ID and the anonymous device ID, which merges earlier browsing into the member's profile.
- Logout calls `reset()`, so the next person on a shared device starts fresh.

## In Amplitude

| What | Link |
| --- | --- |
| Dashboard | [Checkout drop-off and reward impact](https://app.amplitude.com/analytics/morning-waterfall-820600/dashboard/a1mzz870) |
| Survey | [Post-order star rating](https://app.amplitude.com/guides-surveys/morning-waterfall-820600/surveys/922127/114453) (test mode, see below) |
| Session replay | [Delivery-slot drop-off](https://app.amplitude.com/analytics/morning-waterfall-820600/session-replay/project/922127/search/replay?sessionReplayId=773f5fd8-c6e2-426e-bff8-37f3db4f9b45%2F1796333211329) |

**Finding:** the biggest drop is at the delivery slot step. Every same-day slot is full, and shoppers who wanted one left. Details and recommendations are in [INVESTIGATION.md](docs/INVESTIGATION.md).

## Trade-offs and shortcuts

- **Simulated data.** Traffic comes from `scripts/simulate_shoppers.py`: five personas driving real headless Chromium, so events and replays are real browser sessions. Rates illustrate the method, not real behaviour. Same-day slots are seeded full on purpose, as a flaw to find.
- **Fake payments.** Only public test card numbers are accepted; card details are never stored or logged.
- **SQLite, no migration tool.** Enough for one process. `upgrade()` in `app/db.py` brings an older database (the demo's volume) up to date at startup; with Postgres this becomes Alembic.
- **Plain forms, no front-end framework**, so all browser tracking lives in one file, `app/static/js/analytics.js`.
- **Segments computed in the app**, to keep the server-side logic visible and tested.
- **Guest checkout.** Guests earn no reward. Their events carry the browser's device ID and `is_member` = false. If they join on the same device, Amplitude merges their events and the app attaches their guest orders to the account. A guest who joins on another device stays unmatched; matching by email would mean storing it on guest orders, which the app avoids.
- **Two rewards, kept apart.** The basket reward comes with every member order; the survey reward only with 5 stars. Each has its own code and `source` (`basket` or `survey`) on Discount Issued, so the survey's effect is measured on its own. Rewards never apply by themselves: the member picks one code at checkout.
- **The server trusts the 5-star claim.** Survey answers go to Amplitude, not the app, so the server can't check the rating behind a claim. In production it would confirm the rating first ([SURVEY.md](docs/SURVEY.md#how-the-reward-works)).
- **The survey runs in test mode.** Publishing a survey needs a paid Amplitude plan; this project is on the free one. In test mode the survey works fully, but only for browsers added as testers, so it is shown live rather than to every visitor ([SURVEY.md](docs/SURVEY.md#test-mode-not-published)).
