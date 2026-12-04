# Hosted demo on Fly.io

The demo is the same container as local, on one Fly machine with a volume for SQLite. Config is in [fly.toml](../fly.toml); secrets are set with `fly secrets set` and never committed.

## What's different from a local run

| Setting | Demo | Why |
|---|---|---|
| `APP_ENV` | `demo` | Every browser and server event carries `env: demo`, so demo traffic can be filtered apart from local and simulated traffic in the same Amplitude project. |
| `REPLAY_SAMPLE_RATE` | `0.2` | Records 1 in 5 sessions: enough to find examples, well under the Free plan's replay limit if the link spreads. |
| `HTTPS_ONLY` | `true` | The session cookie is `Secure`, because Fly serves the app over HTTPS only. |
| `DATABASE_URL` | `sqlite:////data/pantryrun.db` | On the mounted volume, so orders and unsent outbox rows survive redeploys and restarts. |

The app itself also guards the demo everywhere:

- Sign-up only accepts made-up addresses ending in `@example.test`, so no real email is ever stored.
- The footer says that the site records sessions, with typed text hidden.
- Payment only accepts the public test card.

## Why one machine and a volume

SQLite is one file, so it lives on one volume attached to one machine. The machine stops when idle and starts on the next request. Unsent events wait in the outbox table on the volume, and the dispatcher sends them when the machine starts again. Moving to Postgres is a `DATABASE_URL` change, and that would allow more than one machine.

## Deploy

Once, after installing `flyctl` and signing in with `fly auth login`:

```
fly apps create pantryrun-demo
fly volumes create pantryrun_data --region iad --size 1 --app pantryrun-demo
fly secrets set AMPLITUDE_API_KEY=<project API key> SESSION_SECRET=<long random string> --app pantryrun-demo
```

Then, for every release:

```
fly deploy
```

If the app name is taken, choose another name and change `app` in `fly.toml` to match. The container seeds the catalog and the next week of delivery slots on every start, so same-day slots stay full and the delivery-slot flaw is still there to find.

## Check it

1. Open `https://pantryrun-demo.fly.dev/health`. It should return `{"status":"ok"}`.
2. Sign up with `you@example.test`, place an order with the test card, and answer the survey.
3. In Amplitude, filter on `env = demo`: the browser events, `Order Completed` and the survey events should all be there.
