# Post-checkout reward survey

One survey, shown to PantryRun Perks members on the order confirmation page. It asks what they'd like rewarded next time, then gives them a discount on their next order.

**Why a survey after checkout:** a shopper who has just ordered is at their most satisfied, and the question a grocer cares about is whether they come back. A reward they can use on the next order gives them a reason to, and the answer tells us what they want more of.

Amplitude: [PantryRun: post-checkout reward survey](https://app.amplitude.com/guides-surveys/morning-waterfall-820600/surveys/922127/114262) (survey 114262 in project 922127).

## What it shows

| Step | Content | Button |
| --- | --- | --- |
| 1 | "What should we reward you with next time?" Single choice, required: Organic and fresh produce · Meat and seafood · Plant-based protein · PantryRun Essentials pantry staples · Bigger family shops. A hidden field records `order_id` from the trigger event. | Submit |
| 2 | "Your reward is ready. Claim it now and it applies automatically at your next checkout." | Claim my reward: **Run callback `claim_reward`** |

The answer is recorded by Amplitude on its automatic `[Guides-Surveys] Survey Submitted` event, in the `Survey Response` property. PantryRun doesn't duplicate it.

## Targeting, and why

| Setting | Value | Why |
| --- | --- | --- |
| Trigger | On event tracked: `Order Confirmation Viewed`, 3-second delay | Guides and Surveys only reacts to events the **browser** SDK tracks, so the trigger has to be a browser event. `Order Completed` stays on the server, where it's accurate. The delay lets the shopper see their confirmation first. |
| Audience | Event properties of the trigger: `loyalty_member` is `true` and `holdout_group` is `false` | The browser has these the moment the page loads. User properties set from the server can arrive a moment later, so a shopper who signs up and orders within a minute could be missed. A behavioural cohort would lag too, because cohorts sync on a schedule. |
| Page | URL contains `/orders/` | A second guard: only the confirmation page. |
| Frequency | At most once per user every 30 days; never again after it's completed or dismissed | Reward a habit without nagging at every order. It matches the one-reward-per-30-days rule on the server. |
| Holdout | 10% of members, chosen at random at sign-up, never see it | An honest comparison group. Comparing people who answered with people who didn't is biased, because people who answer surveys are already more engaged. |

## How the reward works

1. The "Claim my reward" button runs the `claim_reward` callback registered in `app/static/js/analytics.js`.
2. That posts to `/api/rewards/claim` with the CSRF token and the browser's device and session IDs.
3. The server issues at most one reward per member per 30 days. Its category comes from the member's `top_affinity` segment ([SEGMENTS.md](SEGMENTS.md)). The server records `Discount Issued`, and the browser shows the code in a toast.
4. The reward applies automatically at the next checkout. The order records `Discount Redeemed` alongside `Order Completed`.

**Known limitation:** the callback can't read which answer was chosen. So the reward category comes from what the member buys (server-side segments), while what they *say* they want lives in Amplitude's `Survey Response`. In production you'd sync a `Survey Response` cohort to the CRM and personalise from both.

## How we measure whether it worked

All from events PantryRun already tracks, counted per user.

| Question | Chart |
| --- | --- |
| How many saw it and answered? | `[Guides-Surveys]` shown event vs `Survey Submitted`, uniques. Response rate = answered ÷ shown. |
| How many claimed and used a reward? | `Discount Issued` vs `Discount Redeemed`, uniques. Redemption rate = redeemed ÷ issued. |
| Does the loop complete? | Funnel: `Order Completed` → `Survey Submitted` → `Discount Issued` → `Discount Redeemed`, 30-day window |
| **Does it bring members back?** | Retention: `Order Completed` → `Order Completed`, 30 days, broken down by `holdout_group`. If the survey works, the shown group's second-order rate beats the holdout's. |
| Do members want what they buy? | `Survey Submitted` by `Survey Response`, against `Order Completed` by `segments` |

With simulated traffic the holdout is only a handful of people, so any difference illustrates the method; it isn't a result.

## Status and what's left in the Amplitude UI

Created through Amplitude's API as an **unpublished draft**. The content, trigger, filters, page and frequency are set. Three things can only be done in the UI:

1. **Set the "Claim my reward" button's action to Run callback, named exactly `claim_reward`.** The API can't create callback buttons, so the draft has a "complete" action as a placeholder.
2. **Check the trigger filters.** `loyalty_member` and `holdout_group` are sent as JSON booleans and the filters compare to `true` / `false`. Confirm the UI shows them as expected, and test before publishing (test mode or the Guides and Surveys debugger).
3. **Publish.**
