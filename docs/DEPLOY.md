# Live demo on Fly.io

The live demo runs the same Docker container as a local install, on one Fly.io machine, with a storage volume that keeps the SQLite database between restarts. The configuration is in [fly.toml](../fly.toml). Secrets, such as the Amplitude API key, are set with `fly secrets set` and never committed.

## How it differs from a local install

| Setting | On the demo | Why |
| --- | --- | --- |
| `APP_ENV` | `demo` | Every event carries `env: demo`, so demo traffic can be filtered apart in Amplitude |
| `HTTPS_ONLY` | `true` | The login cookie is only ever sent over HTTPS |
| `DATABASE_URL` | `sqlite:////data/pantryrun.db` | Stored on the volume, so orders and unsent events survive restarts |

The same safeguards apply everywhere: sign-up only accepts `@example.test` addresses, payment only accepts the test card, and the page footer tells visitors that sessions are recorded with typed text hidden.

**Why one machine:** SQLite is a single file on a single volume, so only one machine can use it. The machine stops when nobody is using the demo; events not yet sent wait in the database and go out when it starts again.

## Deploying

Once, after `fly auth login`:

```
fly apps create pantryrun-demo
fly volumes create pantryrun_data --region iad --size 1 --app pantryrun-demo
fly secrets set AMPLITUDE_API_KEY=<project API key> SESSION_SECRET=<long random string> --app pantryrun-demo
```

For each new version, run `fly deploy`. If the app name is already taken, change `app` in `fly.toml`. Every start adds the catalog and the next week's delivery slots if they're missing, so today's slots are always full.

## Checking it works

1. `https://pantryrun-demo.fly.dev/health` returns `{"status":"ok"}`.
2. Sign up as `you@example.test`, order with the test card, and answer the survey (see [SURVEY.md](SURVEY.md#test-mode-not-published) for how to see it).
3. In Amplitude, filter on `env = demo`: the browser events, `Order Completed` and the survey events should all be there.
