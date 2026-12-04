# Hosted demo on Fly.io

The same container as local, on one Fly machine with a volume for SQLite. Config: [fly.toml](../fly.toml). Secrets are set with `fly secrets set`, never committed.

## Differences from local

| Setting | Demo | Why |
| --- | --- | --- |
| `APP_ENV` | `demo` | Every event carries `env: demo`, so demo traffic filters apart in Amplitude |
| `REPLAY_SAMPLE_RATE` | `0.2` | 1 in 5 sessions: enough examples, well under the Free plan's replay limit |
| `HTTPS_ONLY` | `true` | The session cookie is `Secure` |
| `DATABASE_URL` | `sqlite:////data/pantryrun.db` | On the volume, so orders and unsent outbox rows survive restarts |

The app guards every environment: sign-up only accepts `@example.test` addresses, payment only the test card, and the footer says sessions are recorded with typed text hidden.

**One machine:** SQLite is one file on one volume. The machine stops when idle; unsent events wait in the outbox and go out when it starts again.

## Deploy

Once, after `fly auth login`:

```
fly apps create pantryrun-demo
fly volumes create pantryrun_data --region iad --size 1 --app pantryrun-demo
fly secrets set AMPLITUDE_API_KEY=<project API key> SESSION_SECRET=<long random string> --app pantryrun-demo
```

Each release: `fly deploy`. If the name is taken, change `app` in `fly.toml`. Every start seeds the catalog and next week's slots, so same-day slots stay full.

## Check it

1. `https://pantryrun-demo.fly.dev/health` returns `{"status":"ok"}`.
2. Sign up as `you@example.test`, order with the test card, answer the survey.
3. In Amplitude, filter `env = demo`: browser events, `Order Completed` and survey events are there.
