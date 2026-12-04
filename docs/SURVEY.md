# Post-checkout reward survey

[Survey 114262](https://app.amplitude.com/guides-surveys/morning-waterfall-820600/surveys/922127/114262), published 3 December 2026. It asks PantryRun Perks members what they'd like rewarded next time, then gives them a discount on their next order.

**Why after checkout:** a shopper who has just ordered is at their most satisfied, and the question that matters to a grocer is whether they come back. The reward gives them a reason to; the answer says what they want more of.

## Content

| Step | Content | Button |
| --- | --- | --- |
| 1 | "What should we reward you with next time?" Single choice: organic produce, meat and seafood, plant-based protein, PantryRun Essentials staples, bigger family shops. A hidden field records `order_id`. | Submit |
| 2 | "Your reward is ready. It applies automatically at your next checkout." | Claim my reward: runs callback `claim_reward` |

Amplitude records the answer on `[Guides-Surveys] Survey Submitted`.

## Targeting

| Setting | Value | Why |
| --- | --- | --- |
| Trigger | `Order Confirmation Viewed`, 3-second delay | Guides and Surveys only reacts to browser events, so the trigger can't be the server's `Order Completed`. The delay lets the shopper see the confirmation first. |
| Audience | Trigger properties `loyalty_member` = true and `holdout_group` = false | The browser has these at page load. Server-set user properties can arrive a moment later, and cohorts sync on a schedule, so either could miss a shopper who signs up and orders within a minute. |
| Page | URL contains `/orders/` | A second guard: only the confirmation page |
| Frequency | Once per 30 days; never again after completing or dismissing | Rewards a habit without nagging; matches the server's one-reward-per-30-days rule |
| Holdout | 10% of members, assigned at sign-up, never see it | An honest comparison group. Comparing answerers with non-answerers is biased, because people who answer are already more engaged. |

## How the reward works

1. "Claim my reward" runs `claim_reward` in `analytics.js`, which posts to `/api/rewards/claim` with the CSRF token and the browser's IDs.
2. The server issues at most one reward per member per 30 days, in the category of their `top_affinity` segment ([SEGMENTS.md](SEGMENTS.md)), and records `Discount Issued`.
3. The reward applies at the next checkout, and the order records `Discount Redeemed`.

**Limitation:** the callback can't read the chosen answer, so the reward follows what the member buys, not what they said.

## How we measure it

All from events already tracked, per user. Results are in [INVESTIGATION.md](INVESTIGATION.md#3-does-the-reward-bring-members-back).

| Question | Chart |
| --- | --- |
| How many answered? | `Survey Submitted` vs survey shown |
| How many claimed and used a reward? | `Discount Issued` vs `Discount Redeemed` |
| Does the loop complete? | Funnel: Order Completed → Survey Submitted → Discount Issued → Discount Redeemed, 30-day window |
| **Does it bring members back?** | Retention: Order Completed → Order Completed, 30 days, by `holdout_group`. It works if the shown group's second-order rate beats the holdout's. |
| Do members want what they buy? | Survey answers against `segments` |

The content, trigger, filters and frequency were set through Amplitude's API; the callback action and publishing were done in the UI, because the API can't do either.
