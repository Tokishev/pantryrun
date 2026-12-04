# Amplitude definitions

What lives in Amplitude rather than in code, exported so it can be reviewed and rebuilt in another project. Exported on 3 December 2026 from project 922127. Owner emails, tester IDs and the flag's bucketing salt were removed.

| File | What it is | Rebuild it with |
|---|---|---|
| [survey.json](survey.json) | The post-checkout reward survey: trigger, targeting, 30-day cooldown, both steps, and the `claim_reward` callback | Guides & Surveys UI, or `amp surveys create` with this body; publish in the UI |
| [dashboard.json](dashboard.json) | The six-chart dashboard and each chart's definition | Each `chart` object as the `chart` input of the Amplitude MCP `query_amplitude_data`; chart 2 by hand from its raw definition (funnel breakdown on step 4) |

The reasoning behind them is in [../SURVEY.md](../SURVEY.md) and [../INVESTIGATION.md](../INVESTIGATION.md). Charts 1 and 2 still start at `Product Searched`; they move to the new funnel (with `Product List Viewed`) after the next simulator run.
