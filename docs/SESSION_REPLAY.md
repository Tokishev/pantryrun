# Session Replay

Session Replay is on for every PantryRun page. It records what shoppers see and do, so a drop-off in a funnel can be watched rather than guessed at.

## How replays connect to users and events

- **One SDK instance.** The Session Replay plugin is added to the same Browser SDK instance as analytics, before the single `init()` call (`app/static/js/analytics.js`). Every replay therefore has the same device ID, session ID and user ID as the events. Amplitude adds `[Amplitude] Session Replay ID` to each event in the session.
- **Server events join the replay.** Every form post and fetch call carries the browser's device and session IDs to the server, and server events (`Loyalty Account Created`, `Order Completed` …) are sent with them. They appear in the same session timeline as the browser events.
- **Identity carries through.** A shopper who browses anonymously and then signs up stays in one replay. The server's `Loyalty Account Created` event links the anonymous device to the loyalty ID, so the whole replay shows up on the member's profile.

The investigated replay below shows all three: anonymous browsing, then `Loyalty Account Created` (a server event), then the delivery page, in one session, under one user.

## Privacy choices

The rule: record what explains behaviour (products, prices, slots, search terms), and never record what identifies a person or could be misused (contact details, passwords, payment details, addresses, usable codes).

| Field or area | Treatment | Why |
| --- | --- | --- |
| All text inputs: email, password, address, card fields | **Masked** (the SDK default for inputs) | Personal data never leaves the browser. Confirmed in a real replay: the sign-up email and password record as `****`. |
| Payment card block | **Blocked** (`amp-block`): replaced by a grey box | Card details must not be recorded at all, not even as masked characters with their length. |
| Delivery address on the confirmation page | **Masked** (`amp-mask`) | Last-mile data says where someone lives. |
| Reward codes (My Rewards page, reward toast) | **Masked** (`amp-mask`) | A usable discount code works like a credential. |
| Search box | **Unmasked** (`amp-unmask`) | Search terms explain funnel drop-off. The page asks shoppers not to type personal details into search. |
| Product names, prices, delivery slots | Visible | Needed to understand behaviour; not personal. |

**Two layers.** The SDK sets the masking level to `medium`. The project's Session Replay privacy settings in Amplitude are also `Medium`, and remote settings override the SDK. So the project owner can tighten masking (for example to `Conservative`, which masks all text) without a code change. I didn't choose `Conservative` here because it would hide product names and slot times, which the investigation depends on.

Replays are kept for 30 days on this plan.

## Sample rate

**PantryRun: 100% (`REPLAY_SAMPLE_RATE=1.0`).** Traffic is a few dozen simulated sessions a day, far under the Free plan's 10,000 replays a month, and every session is worth seeing while the method is being shown. The rate comes from server config, rendered into the page, so it changes without a code change. Amplitude's remote sampling settings can override it too. The public demo on Fly.io uses 20% (`REPLAY_SAMPLE_RATE=0.2`), because anyone with the link can create sessions there.

**For a high-traffic customer, work backwards from what the team will actually watch, then check the quota.**

1. Start from the replay quota, which is shared by every project in the organisation, and decide this site's share. Example: a grocer with 3,000,000 web sessions a month and 45,000 replays a month for this site.
2. Sample rate = replays you can afford ÷ sessions: 45,000 ÷ 3,000,000 = **0.015 (1.5%)**.
3. Check it's enough: 1.5% is about 1,500 replays a day, plenty to see patterns, and more than any team watches.
4. Spend the budget where questions are. Raise the rate temporarily on a page under investigation (or use targeted capture for sessions that hit a specific event), then lower it again.
5. Set it through Amplitude's remote settings, not code, so it can change without a deploy.

## Investigation: the delivery-slot drop-off

**Where:** in Amplitude's funnel (Product Searched → Cart Item Added → Checkout Started → Delivery Slot Selected → Order Completed, 1-hour window, 3 Dec 2026), 71 shoppers searched, 69 added to cart, 55 started checkout and **37 chose a delivery slot**. 37 ordered. The biggest drop is Checkout Started → Delivery Slot Selected: 18 of 55 shoppers (33%) left there.

**Replay:** [shopper pr_674f1ab10c6f, 3 Dec 2026, 21:26 UTC](https://app.amplitude.com/analytics/morning-waterfall-820600/session-replay/project/922127/search/replay?sessionReplayId=773f5fd8-c6e2-426e-bff8-37f3db4f9b45%2F1796333211329) (10 seconds).

What it shows:

1. Anonymous: searches "sourdough", adds a Sourdough Loaf, browses Bakery and adds organic bread.
2. Goes to checkout, joins PantryRun Perks. The sign-up email and password appear only as `****`. `Loyalty Account Created` arrives from the server in the same session, and from then on every event carries the user ID.
3. `Checkout Started` with a $10.48 cart, then the delivery page.
4. **Taps the greyed "Same-day delivery · Today" slots five times in under three seconds**: the first slot three times, the second twice. Nothing happens; they're full.
5. No `Delivery Slot Selected`. The session ends on the delivery page.

**Why:** the page leads with four large same-day slots that are all full and look tappable. The open slots, and the $7.99 fee for carts under $50, are below the fold. A shopper who wanted delivery today has no way to know nothing is available except by tapping, and the next option isn't on screen.

**Recommendation:**

1. Show the next available slot first, and collapse same-day when it's fully booked.
2. Show the delivery fee in the cart, before checkout, not at the bottom of the slot page.
3. Alert on the Checkout Started → Delivery Slot Selected conversion.

**Caveat:** the traffic is simulated and the flaw was planted to demonstrate the method. The numbers illustrate it; they aren't a real conversion rate.

## Notes from reviewing the replays

- **Some simulated sessions have no replay, or a cut-short one.** 19 replays matched `Checkout Started`, fewer than the 55 shoppers who started checkout. The simulator closes each browser about 2 seconds after its last action, which isn't always long enough for Session Replay to upload. Real shoppers don't close their browser that fast, but the simulator should wait longer.
- **`[Guides-Surveys] Engagement Booted` fires on every page view.** It's Amplitude's own event and harmless, but it roughly doubles the event count per session. Filter it out of event charts.
