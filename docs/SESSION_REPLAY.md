# Session Replay

Session Replay records what shoppers see and do on each page, so a drop-off in the funnel can be watched rather than guessed at. It runs on every page of PantryRun.

## Connected to users and events

- **One SDK.** The replay plugin is added to the same Browser SDK that sends analytics, before it starts in `analytics.js`, so replays share the events' device, session and user IDs.
- **Server events appear in the replay.** Forms and background requests pass the browser's device and session IDs to the server, which sends its events with them, so `Loyalty Account Created` and `Order Completed` appear in the same session timeline.
- **Identity carries through.** Anonymous browsing and the sign-up that follows stay in one replay, which appears on the member's profile.

## Privacy choices

Record what explains behaviour (products, prices, slots, search terms). Never record what identifies a person or could be misused.

| Field | Treatment | Why |
| --- | --- | --- |
| All text fields (email, password, address, card) | Masked, the SDK's default | Personal data never leaves the browser. In a real replay, the sign-up email and password appear as `****`. |
| Payment card section | Blocked (`amp-block`) | Not even the length of the card details is recorded |
| Delivery address on confirmation | Masked (`amp-mask`) | It says where someone lives |
| Reward codes | Masked (`amp-mask`) | A usable code works like a credential |
| Search box | Unmasked (`amp-unmask`) | Search terms explain drop-off; the page asks shoppers not to type personal details there |
| Product names, prices, slots | Visible | Needed to understand behaviour; not personal |

The SDK's masking level is `medium`, matching the project's privacy setting in Amplitude. The project setting takes priority over the code, so whoever runs the project can tighten masking to `Conservative` (all text hidden) without changing the app. It's left at `medium` because `Conservative` would hide the product names and slot times the investigation relies on. Replays are kept for 30 days.

## Sample rate

**PantryRun records 100% of sessions, locally and on the demo.** Traffic is a few dozen sessions a day, far below the replay quota, and recording simply stops if the quota runs out, so a lower rate would only lose sessions worth watching. The rate is set by `REPLAY_SAMPLE_RATE` (default `1.0`).

**For a site with heavy traffic, start from the replay budget, not a percentage:**

1. **Rate = replays this project can spend ÷ sessions a month.** The quota is shared by every project in the organisation. Example: 45,000 ÷ 3,000,000 sessions = **1.5%**.
2. **Check the rarest flow that matters.** 1.5% is plenty for broad patterns, but a step only 0.5% of sessions reach gets about 55 replays a week. If that's too few, raise the rate or target that flow.
3. **Set it in Amplitude's Session Replay settings, not in code.** That rate overrides the SDK's and changes without a deploy, for example during an incident. Amplitude suggests starting near 1% and raising it over a few days.
4. **Pick how the quota is spent:** a fixed rate for steady traffic; dynamic sampling, which resets the rate daily so the quota lasts the month, for seasonal peaks; or Targeted Replay Capture (a Growth and Enterprise add-on), for example 100% of sessions reaching `/checkout/*` plus 1% of the rest. Targeted capture records only from the moment its condition matches, so trigger it early enough to see what led there.
5. **Watch it.** Chart `[Amplitude] Replay Captured` against the quota, and bookmark replays used as evidence so retention doesn't delete them.

## Investigation: the delivery-slot drop-off

**Where:** the biggest drop in the main funnel is between Checkout Started and Delivery Slot Selected ([current numbers](INVESTIGATION.md#1-drop-off-and-loyalty-onboarding)), and shoppers who leave there leave on the slot page itself.

**Replay:** [shopper pr_ef005f38b184, 6 Dec 2026, 12:53 UTC](https://app.amplitude.com/analytics/morning-waterfall-820600/session-replay/project/922127/search/replay?sessionReplayId=15558b52-9159-42eb-aa3d-3f881505f5db%2F1796561599893), 10 seconds, on the redesigned slot page.

1. Anonymous: searches "sourdough", adds a Sourdough Loaf, browses Bakery, adds a store-brand loaf.
2. `Checkout Started` with an $8.98 cart, then joins PantryRun Perks at checkout; email and password show as `****`. `Loyalty Account Created` arrives from the server in the same session, and every later event carries the user ID.
3. The delivery page opens. `Delivery Options Viewed` records `same_day_available` = false and a $7.99 delivery fee.
4. **Taps today's full slots three times.** Nothing happens; they're full. Tomorrow's open slots are on the same screen, just below.
5. No `Delivery Slot Selected`. The session ends there.

**Why:** the redesign put every day in the same compact row, so the open slots are now in plain sight, and this shopper still left. They wanted same-day delivery, and the page only tells them it's fully booked once they get there. The $7.99 fee, almost as much as the $8.98 cart, is in a note at the bottom of the page. This shopper is one of the simulator's scripted types, so the replay shows how to investigate, not how real shoppers behave. Recommendations are in [INVESTIGATION.md](INVESTIGATION.md#recommendations).

**Notes from reviewing replays:**

- Some simulated sessions have no replay, or a short one: the simulator closes each browser about 2 seconds after its last action, sometimes before the replay finishes uploading.
- `[Guides-Surveys] Engagement Booted` is sent on every page view and roughly doubles the event count. Leave it out of event charts.
