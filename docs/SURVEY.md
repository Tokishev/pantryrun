# Post-order star rating

[Survey 114453](https://app.amplitude.com/guides-surveys/morning-waterfall-820600/surveys/922127/114453), built with Amplitude Guides and Surveys. After an order, PantryRun Perks members rate their experience from 1 to 5 stars. A 1-star rating asks what went wrong; a 5-star rating offers 10% off the next order, on top of the basket reward every member order already earns.

It replaced an earlier survey that asked which reward members wanted ([114262](https://app.amplitude.com/guides-surveys/morning-waterfall-820600/surveys/922127/114262), now archived). Amplitude doesn't let a survey's questions change once it has answers, so the rating had to be a new survey.

**Why right after checkout:** the order has just happened, so the rating is about this experience, not a memory of it. Unhappy shoppers can say why while it's fresh, and happy ones get a reason to come back.

## Content

| Step | Shown when | Content | Button |
| --- | --- | --- | --- |
| 1 | Always | "How was your PantryRun experience?" 1–5 stars. A hidden field records `order_id`. | Submit, which branches on the rating |
| 2 | 1 star | "Sorry about that. What went wrong?" Free text. | Send |
| 3 | 2–4 stars | "Thanks for your feedback." | Done |
| 4 | 5 stars | "Glad you liked it! Here's 10% off your next order." | Claim 10% off: runs callback `claim_reward` |

Amplitude records each answer as a `[Guides-Surveys] Survey Submitted` event.

## Who sees it, and when

| Setting | Value | Why |
| --- | --- | --- |
| Trigger | `Order Confirmation Viewed`, after 2 seconds | Surveys can only react to browser events, so the trigger can't be the server's `Order Completed`. The delay lets the shopper see their confirmation first. |
| Audience | The trigger event's `loyalty_member` = true and `holdout_group` = false | Only members can hold a reward. The page already knows both values when it loads. User properties set by the server can arrive a moment later, and Amplitude cohorts only update on a schedule, so either could miss a shopper who joins and orders within a minute. |
| Page | The web address contains `/orders/` | A second check that it only shows on the confirmation page |
| How often | After every order, even if the member answered or dismissed it before | Every order can be rated, so the whole loop can be shown with any order. With real customers, a limit such as once a month would stop it nagging regulars. |
| Holdout | 10% of members, chosen at sign-up, never see it | A fair comparison group. Comparing members who rate with those who don't would be misleading, because people who answer surveys are already more engaged. |

## How the reward works

Every member order already earns a **basket reward**, whether or not the member rates it (`source` = `basket`, see [SEGMENTS.md](SEGMENTS.md#basket-reward)). The survey adds a second one:

1. The "Claim 10% off" button runs `claim_reward` in `analytics.js`. It sends a request to `/orders/<id>/reward` with the page's security token and the browser's device and session IDs.
2. The server issues one survey reward per order (a double click returns the same one) and records `Discount Issued` with `source` = `survey`, in the same browser session. The page reloads and shows the new code below the basket reward's.
3. Rewards are never applied automatically. At checkout the member picks one code from the **Discount code** list, which shows both kinds, and the order records `Discount Redeemed`.
4. Guests don't see the survey and can't claim: guest orders earn neither reward. Members in the holdout still get basket rewards; only the survey is withheld.

**A known gap:** the app never sees the rating, because answers go to Amplitude, not to PantryRun. Only the 5-star step's button makes the claim, but the server can't check that it really followed a 5-star answer. That's acceptable for a demo. In production the server would confirm the rating first, for example by reading the survey's answers from Amplitude, or the app would collect the rating itself and send it to Amplitude as an event.

## How we measure it

Every question can be answered from events that are already tracked, counted per member.

| Question | Chart |
| --- | --- |
| How do members rate orders? | `Survey Submitted`, broken down by the rating |
| What goes wrong? | 1-star answers' text, and their sessions in Session Replay |
| Does the reward loop complete? | Funnel: Order Confirmation Viewed (member) → Survey Submitted → Discount Issued (`source` = `survey`) → Discount Redeemed, 30-day window |
| **Does it bring members back?** | Retention: Order Completed → Order Completed over 30 days, split by `holdout_group`. The survey works if members who were asked to rate come back more often than the holdout. Both groups get basket rewards, so any difference is down to the survey. |
| Who rates low? | Ratings against `segments` and `is_first_order` |

## Built through the API and the UI

The content, trigger, audience, page, frequency and the claim button (step 4's "Claim 10% off" runs `claim_reward`, then completes the survey) were set up through Amplitude's API. Two things can only be done in Amplitude's web app:

1. **Branching on Submit (step 1):** if the rating is 1, go to step 2; if it's 5, go to step 4; otherwise go to step 3. Done on 6 December 2026.
2. **Publishing.** Not done: see below.

**Charting the answers:** each answer, including the hidden `order_id`, is its own `Survey Submitted` event. Rating charts therefore filter on the star question (`[Guides-Surveys] Question UUID` = `90d990b0-0ed9-4eae-a3b4-fb0b1b76c40f`) and read the stars from `[Guides-Surveys] Survey Response Number`.

## Test mode, not published

The Amplitude project is on the free Starter plan, and publishing a survey requires the paid Plus plan. So survey 114453 runs in **test mode**: it behaves exactly as if published, but only for browsers listed as testers, identified by their Amplitude device ID.

All three paths were tested this way on 6 December 2026, with one member and one order per path: 1 star led to the feedback question, 3 stars to the thank-you, and 5 stars to the claim, whose button issued the 10% reward and showed its code.

To show it in a new browser:

1. Open the demo and run `amplitude.getDeviceId()` in the browser console.
2. Add that ID as a tester in the survey's **Testing** section, or through the API (`flag_config.testers`).
3. Sign up or log in, place an order, and wait 2 seconds on the confirmation page. Members in the 10% holdout never see it; if that happens, sign up again with a new account.

Logging out gives the browser a new device ID (`amplitude.reset()`), so it stops being a tester until the new ID is added. Answers given in test mode are marked `[Guides-Surveys] Is From Test Mode`.

To go live, upgrade the plan and press **Publish** in the survey editor. Nothing else needs to change.

## If the survey doesn't appear

Amplitude's survey script starts itself after half a second unless `analytics.js` starts it first. On a very slow connection it could start on its own, without its link to analytics, and then it wouldn't see `Order Confirmation Viewed`. Check this first if the survey ever fails to show.
