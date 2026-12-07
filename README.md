# PantryRun

PantryRun is a small grocery delivery web app, built to show end-to-end product analytics with Amplitude.

Shoppers search for products, add them to a cart and check out, either as guests or as members of the PantryRun Perks loyalty program. Members earn a reward with every order, matched to what they bought (for example 10% off organic produce, or free delivery). After an order, members rate it from 1 to 5 stars: a 1-star rating asks what went wrong, and a 5-star rating earns an extra 10% off the next order. A guest who joins after ordering keeps that order on their new account.

![PantryRun search results](docs/screenshot.png)

Everything in the app is fake: products, accounts, addresses, payments and traffic.

**Live demo:** https://pantryrun-demo.fly.dev. Sign up with any `@example.test` email. The payment page is pre-filled with a made-up address and a public test card, so placing an order takes one click.

## Run it locally

You need Python 3.12, [uv](https://docs.astral.sh/uv/) and GNU Make.

```
git clone https://github.com/Tokishev/pantryrun.git && cd pantryrun
cp .env.example .env      # then set SESSION_SECRET (and AMPLITUDE_API_KEY to send events)
make setup                # installs dependencies, and a headless browser for the simulator
make seed                 # adds 40 products and a week of delivery slots
make run                  # starts the app at http://localhost:8000
make test                 # code checks and the test suite; tests never send events
make simulate             # optional: 60 simulated shoppers (run it while `make run` is running)
```

On Windows PowerShell, use `Copy-Item .env.example .env` for the second line.

| Setting in `.env` | Required | What it does |
| --- | --- | --- |
| `SESSION_SECRET` | Yes | Signs the login cookie. Any long random string, for example from `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `AMPLITUDE_API_KEY` | No | Your Amplitude project's API key. Leave it empty to run without analytics: server events are stored but not sent. |
| `DATABASE_URL` | No | Where the database file lives. Default `sqlite:///./pantryrun.db` |
| `REPLAY_SAMPLE_RATE` | No | Share of visits recorded by Session Replay, from 0 to 1. Default `1.0` (every visit) |
| `APP_ENV` | No | A label sent with every event, to tell local and demo traffic apart. Default `local` |
| `HTTPS_ONLY` | No | Set to `true` when the app is served over HTTPS, so the login cookie is only sent securely. Default `false` |

## How it's built

One Python web app (FastAPI) renders the pages and stores its data in a SQLite database. The browser sends its events straight to Amplitude. Server events are first saved to a table in the same database, in the same step as the change they describe, and a background task then sends them to Amplitude. That way an event is never lost, and never sent for something that didn't happen. The live demo runs the same Docker container on Fly.io.

| Document | What it covers |
| --- | --- |
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | The parts of the app, how a request flows through them, and how events reach Amplitude |
| [DATABASE.md](docs/DATABASE.md) | The tables, and what is and isn't shared with Amplitude |
| [TRACKING_PLAN.md](docs/TRACKING_PLAN.md) | Every event and user property, with its type and the reason it exists |
| [SEGMENTS.md](docs/SEGMENTS.md) | The loyalty segment rules and the reward for each order |
| [SURVEY.md](docs/SURVEY.md) | The 1-5 star survey: who sees it, the control group, and the reward |
| [SESSION_REPLAY.md](docs/SESSION_REPLAY.md) | Session Replay setup, privacy masking, and a replay walked through |
| [INVESTIGATION.md](docs/INVESTIGATION.md) | The analysis: where shoppers drop off, and whether the reward works |
| [DEPLOY.md](docs/DEPLOY.md) | How the live demo is hosted on Fly.io |

## What is tracked

What a shopper **sees or tries** is tracked in the browser. What the business **records as fact** (accounts, orders, money, segments and rewards) is tracked by the server, only once it is saved.

| From the browser | From the server |
| --- | --- |
| Product Searched, Product List Viewed, Cart Item Added, Checkout Started, Delivery Options Viewed, Delivery Slot Selected, Order Confirmation Viewed | Loyalty Account Created, Signed In, Order Completed, Segments Updated, Discount Issued, Discount Redeemed |

The server also keeps six properties up to date on each member's profile: `loyalty_member`, `holdout_group`, `signup_date`, `segments`, `top_affinity` and `orders_30d`.

## How shoppers are identified

- Amplitude's browser SDK gives every visitor an anonymous device ID and a session ID. Every form the shopper submits passes them to the server, which adds them to its own events, so browser and server events land in the same session and the same replay.
- Members are identified by a loyalty ID (`pr_` followed by 12 characters), created at sign-up. It is never derived from the email address, and emails never reach Amplitude.
- The sign-up event carries both the new loyalty ID and the device ID, so the shopper's earlier anonymous browsing joins their member profile.
- Logging out clears the member's ID and creates a new device ID, so the next person on a shared device starts fresh.

## In Amplitude

| What | Link |
| --- | --- |
| Dashboard | [Checkout drop-off and reward impact](https://app.amplitude.com/analytics/morning-waterfall-820600/dashboard/a1mzz870) |
| Survey | [Post-order star rating](https://app.amplitude.com/guides-surveys/morning-waterfall-820600/surveys/922127/114453) (in test mode, see below) |
| Session replay | [A shopper leaving at the delivery slot step](https://app.amplitude.com/analytics/morning-waterfall-820600/session-replay/project/922127/search/replay?sessionReplayId=15558b52-9159-42eb-aa3d-3f881505f5db%2F1796561599893) |

**Finding:** the biggest drop-off is at the delivery slot step. 28% of shoppers who start checkout never choose a slot, because every same-day slot is fully booked and shoppers who wanted same-day delivery leave. The details and recommendations are in [INVESTIGATION.md](docs/INVESTIGATION.md).

## Design choices and limits

- **Simulated traffic.** The data comes from `scripts/simulate_shoppers.py`, which drives real browsers through five shopper types. The events and replays are genuine browser sessions, but the rates illustrate the method, not real behaviour. Same-day delivery slots are full on purpose, as a problem for the analysis to find.
- **Fake payments.** Only public test card numbers are accepted, and card details are never stored or logged.
- **SQLite.** A single database file that needs no setup keeps the demo easy to run and share. A production service with real traffic would use a database server such as PostgreSQL.
- **Plain pages, no front-end framework.** The server builds each page, which keeps the app small and puts all browser tracking in one file, `app/static/js/analytics.js`.
- **Segments are worked out by the app**, not in Amplitude, so the rules are easy to read and covered by tests.
- **Guest checkout.** Guests can order without an account but earn no rewards. If a guest then joins on the same device, Amplitude links their earlier activity to the new account and the app moves their order onto it. A guest who joins on a different device isn't matched: that would mean storing guests' email addresses, which the app avoids.
- **Two separate rewards.** Every member order earns a basket reward; a 5-star rating earns a separate 10%. Each has its own code and is labelled separately in Amplitude, so the survey's effect can be measured on its own. The member chooses which code to use at checkout.
- **The 5-star reward isn't verified.** Survey answers go straight to Amplitude, so the app never sees the rating and trusts the claim. In production the server would check the rating first ([SURVEY.md](docs/SURVEY.md#how-the-reward-works)).
- **The survey runs in test mode.** Publishing an Amplitude survey needs a paid plan, and this project is on the free one. In test mode the survey works fully but only appears for browsers registered as testers, so it is shown in a live walkthrough rather than to every visitor ([SURVEY.md](docs/SURVEY.md#test-mode-not-published)).
