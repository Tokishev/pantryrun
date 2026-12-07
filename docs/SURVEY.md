# Post-order star rating

[Survey 114453](https://app.amplitude.com/guides-surveys/morning-waterfall-820600/surveys/922127/114453). After an order, PantryRun Perks members rate their experience from 1 to 5 stars. 1 star asks what went wrong; 5 stars offers 10% off their next order, on top of the basket reward every member order earns.

It replaced an earlier survey that asked which reward members wanted ([114262](https://app.amplitude.com/guides-surveys/morning-waterfall-820600/surveys/922127/114262), archived). Amplitude doesn't allow a survey's questions to change once it has responses, so the rating is a new survey.

**Why after checkout:** the order has just happened, so the rating is about this experience, not a memory of it. Unhappy shoppers say why while it's fresh; happy ones get a reason to come back.

## Content

| Step | Shown when | Content | Button |
| --- | --- | --- | --- |
| 1 | Always | "How was your PantryRun experience?" 1–5 stars. A hidden field records `order_id`. | Submit, which branches on the rating |
| 2 | 1 star | "Sorry about that. What went wrong?" Free text. | Send |
| 3 | 2–4 stars | "Thanks for your feedback." | Done |
| 4 | 5 stars | "Glad you liked it! Here's 10% off your next order." | Claim 10% off: runs callback `claim_reward` |

Amplitude records the answers on `[Guides-Surveys] Survey Submitted`.

## Targeting

| Setting | Value | Why |
| --- | --- | --- |
| Trigger | `Order Confirmation Viewed`, 2-second delay | Guides and Surveys reacts to browser events, so the trigger can't be the server's `Order Completed`. The delay lets the shopper see the confirmation first. |
| Audience | Trigger properties `loyalty_member` = true and `holdout_group` = false | Only members can hold a reward. The browser has these at page load; server-set user properties can arrive a moment later and cohorts sync on a schedule, so either could miss a shopper who joins and orders within a minute. |
| Page | URL contains `/orders/` | A second guard: only the confirmation page |
| Frequency | After every order (no cooldown, and it keeps showing after it was completed or dismissed) | Every order can be rated, so every order can be demoed end to end. At scale, a cooldown (say, once a month) would stop it nagging regulars. |
| Holdout | 10% of members, assigned at sign-up, never see it | An honest comparison group. Comparing raters with non-raters is biased, because people who answer are already more engaged. |

## How the reward works

Every member order already earns a **basket reward**, issued with the order whether or not they rate it (`source` = `basket`, [SEGMENTS.md](SEGMENTS.md#basket-reward)). The survey adds a second one:

1. "Claim 10% off" runs `claim_reward` in `analytics.js`. It posts to `/orders/<id>/reward` with the CSRF token and the browser's device and session IDs in headers.
2. The server issues one survey reward per order (a double click returns the same one) and records `Discount Issued` with `source` = `survey`, in the same browser session. The page reloads and shows the code under the basket reward's.
3. Rewards never apply on their own. At checkout the member picks one code from the **Discount code** drop-down, which lists both kinds; the order then records `Discount Redeemed`.
4. Guests aren't shown the survey and can't claim: guest orders earn neither reward. The holdout still gets basket rewards; only the survey is withheld.

**Trust:** the app never sees the rating, because answers go to Amplitude, not to PantryRun. Only the 5-star step's button calls the claim, but the server can't check that it came from a 5-star answer. Fine for a demo. In production, the server would confirm the rating first, for example from the survey's responses in Amplitude, or the rating would be collected by the app itself and sent to Amplitude as an event.

## How we measure it

All from events already tracked, per user.

| Question | Chart |
| --- | --- |
| How do members rate orders? | `Survey Submitted`, broken down by the rating |
| What goes wrong? | 1-star answers' text, and their sessions in Session Replay |
| Does the reward loop complete? | Funnel: Order Confirmation Viewed (member) → Survey Submitted → Discount Issued (`source` = `survey`) → Discount Redeemed, 30-day window |
| **Does it bring members back?** | Retention: Order Completed → Order Completed, 30 days, by `holdout_group`. It works if the rated group's second-order rate beats the holdout's. Both groups get basket rewards, so the difference is the survey's. |
| Who rates low? | Ratings against `segments` and `is_first_order` |

## Built through the API and the UI

The content, trigger, audience, page, frequency and the claim (step 4's "Claim 10% off" runs the callback `claim_reward`, then completes the survey) were set through Amplitude's API. Two things can only be done in the Amplitude UI:

1. **The branching on Submit (step 1):** Evaluate conditional logic. If the rating = 1, go to step 2; if the rating = 5, go to step 4; otherwise, go to step 3. Done 6 December 2026.
2. **Publishing.** Not done: see below.

**Charting the answers:** each answer is its own `Survey Submitted` event, the hidden `order_id` included, so rating charts filter on the star question (`[Guides-Surveys] Question UUID` = `90d990b0-0ed9-4eae-a3b4-fb0b1b76c40f`) and read the stars from `[Guides-Surveys] Survey Response Number`.

## Test mode, not published

The Amplitude project is on the free Starter plan, and publishing a survey there asks for an upgrade to Plus. So survey 114453 runs in **test mode**: it behaves exactly as published, but only for browsers listed as testers, by Amplitude device ID.

All three paths were tested in test mode on 6 December 2026 (one member, one order per path): 1 star led to the feedback step, 3 stars to the thank-you, and 5 stars to the claim, whose button issued the 10% reward and showed its code.

To show it in a new browser:

1. Open the demo and run `amplitude.getDeviceId()` in the browser console.
2. Add that ID as a tester in the survey's **Testing** section, or through the API (`flag_config.testers`).
3. Sign up or log in, place an order, and wait 2 seconds on the confirmation page. Members in the 10% holdout never see it; join again with a new account if that happens.

Logging out calls `amplitude.reset()`, which gives the browser a new device ID, so it stops being a tester; add the new ID. Responses from test mode are marked `[Guides-Surveys] Is From Test Mode`.

To go live: upgrade the plan, then **Publish** in the survey editor. Nothing else changes.

## Load timing

The project's Guides and Surveys script starts itself after 500 ms unless the analytics plugin in `analytics.js` starts it first. On a very slow connection it could start without the analytics link, so the survey wouldn't see `Order Confirmation Viewed`. Check this first if the survey ever fails to trigger.
