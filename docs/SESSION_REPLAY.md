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

**Where:** the biggest drop in the main funnel is between Checkout Started and Delivery Slot Selected ([current numbers](INVESTIGATION.md#1-drop-off-and-loyalty-onboarding)). When this replay was chosen, on 3 December 2026, 18 of 55 shoppers (33%) had left at that step.

**Replay:** [shopper pr_674f1ab10c6f, 3 Dec 2026, 21:26 UTC](https://app.amplitude.com/analytics/morning-waterfall-820600/session-replay/project/922127/search/replay?sessionReplayId=773f5fd8-c6e2-426e-bff8-37f3db4f9b45%2F1796333211329), 10 seconds.

1. Anonymous: searches "sourdough", adds a Sourdough Loaf, browses Bakery, adds organic bread.
2. Joins PantryRun Perks at checkout; email and password show as `****`. `Loyalty Account Created` arrives from the server in the same session, and every later event carries the user ID.
3. `Checkout Started` with a $10.48 cart, then the delivery page.
4. **Taps the greyed same-day slots five times in under three seconds.** Nothing happens; they're full.
5. No `Delivery Slot Selected`. The session ends there.

**Why:** the page led with four large same-day slots that were all full but looked tappable. The open slots, and the $7.99 fee for carts under $50, were below the first screen. Recommendations are in [INVESTIGATION.md](INVESTIGATION.md#recommendations). The page was redesigned on 6 December so every day uses the same compact row; this replay shows the old layout.

**Notes from reviewing replays:**

- Some simulated sessions have no replay, or a short one: the simulator closes each browser about 2 seconds after its last action, sometimes before the replay finishes uploading.
- `[Guides-Surveys] Engagement Booted` is sent on every page view and roughly doubles the event count. Leave it out of event charts.
