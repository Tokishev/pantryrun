/*
 * analytics.js: the ONLY browser tracking file in PantryRun.
 *
 * base.html loads Amplitude's Unified Script and the Guides and Surveys script first (no async),
 * then this file. This file adds the plugins, initialises the SDK exactly once, keeps identity
 * in sync with the server, hands device and session IDs to the server, and tracks the five
 * browser events. Pages only supply data through data-amp-* attributes.
 *
 * Every call here was checked against Amplitude's docs:
 *   Unified Script snippet  https://amplitude.com/docs/get-started/install-with-snippet
 *   Session Replay plugin   https://amplitude.com/docs/sdks/session-replay/session-replay-plugin
 *   Guides and Surveys      https://amplitude.com/docs/sdks/guides-and-surveys/sdk
 *   Browser SDK 2 reference https://amplitude.com/docs/sdks/analytics/browser/browser-sdk-2/reference
 *   SDK plugins             https://amplitude.com/docs/sdks/sdk-plugins
 */
(function () {
  "use strict";

  // The six browser events. To add one: one line here, plus data-amp-* attributes on the page.
  // Page events fire when a page with data-amp-page="<key>" is arrived at (see below).
  const PAGE_EVENTS = {
    "search-results": "Product Searched",
    "product-list": "Product List Viewed",
    "order-confirmation": "Order Confirmation Viewed",
  };
  // Click events fire when a link with data-amp-click="<key>" is clicked.
  const CLICK_EVENTS = {
    "start-checkout": "Checkout Started",
  };
  // Form events fire when a form with data-amp-form="<key>" is submitted.
  const FORM_EVENTS = {
    "add-to-cart": "Cart Item Added",
    "choose-slot": "Delivery Slot Selected",
  };

  const config = document.currentScript.dataset; // data-api-key, -app-env, -replay-sample-rate
  const amplitude = window.amplitude;
  if (!config.apiKey || !amplitude) {
    return; // no key configured, or an ad blocker stopped the SDK: the app still works
  }

  // --- 1. Plugins, then a single init --------------------------------------------------------
  // Both plugins must be added before init() so they boot with the right identity and session.

  amplitude.add(
    window.sessionReplay.plugin({
      sampleRate: Number(config.replaySampleRate), // from REPLAY_SAMPLE_RATE on the server
      // amp-mask, amp-block and amp-unmask classes in the templates work without extra config.
      // Project privacy settings in Amplitude override this level remotely.
      privacyConfig: { defaultMaskLevel: "medium" },
    }),
  );
  amplitude.add(window.engagement.plugin()); // Guides and Surveys

  // Enrichment plugin (SDK Plugins docs): adds `env` (local or demo) to every tracked event,
  // including autocaptured and survey events, so hosted-demo traffic can be filtered apart.
  // The server adds the same property in app/analytics/dispatcher.py.
  amplitude.add({
    name: "pantryrun-env",
    type: "enrichment",
    execute: async function (event) {
      if (event.event_type !== "$identify") {
        event.event_properties = Object.assign({}, event.event_properties, { env: config.appEnv });
      }
      return event;
    },
  });

  const userId = document.body.dataset.userId; // set by the server only after sign-up or login
  amplitude.init(config.apiKey, {
    ...(userId ? { userId: userId } : {}),
    autocapture: {
      sessions: true, // session start and end: replays need at least one event per session
      pageViews: true,
      elementInteractions: false, // off to keep the event taxonomy clean
      attribution: false,
      formInteractions: false,
      fileDownloads: false,
      frustrationInteractions: false,
      networkTracking: false,
      webVitals: false,
    },
  });

  // --- 2. Identity -------------------------------------------------------------------------

  // After logout, start a fresh anonymous identity so the next person on this device
  // isn't merged into the previous customer. reset() clears the user ID and makes a new device ID.
  if ("loggedOut" in document.body.dataset) {
    amplitude.reset();
  }

  // Hand the browser's IDs to the server, which copies them onto server-side events.
  function ampIds() {
    return {
      deviceId: amplitude.getDeviceId() || "",
      sessionId: String(amplitude.getSessionId() || ""),
    };
  }

  function setHiddenField(form, name, value) {
    let input = form.querySelector(`input[name="${name}"]`);
    if (!input) {
      input = document.createElement("input");
      input.type = "hidden";
      input.name = name;
      form.appendChild(input);
    }
    input.value = value;
  }

  // For fetch calls: CSRF token plus device and session headers.
  window.pantryrunPost = function (url) {
    const ids = ampIds();
    return fetch(url, {
      method: "POST",
      headers: {
        "X-CSRF-Token": document.body.dataset.csrfToken,
        "X-Amp-Device-Id": ids.deviceId,
        "X-Amp-Session-Id": ids.sessionId,
      },
    });
  };

  // --- 3. Events ---------------------------------------------------------------------------

  function propsOf(element) {
    return JSON.parse(element.dataset.ampProps || "{}");
  }

  // Page events fire once per arrival. Adding to cart sends the shopper back to the same
  // search or list page, and a reload shows it again; neither is a new search or view, so
  // skip the page event when the page is a reload or comes straight back to itself.
  const navigation = performance.getEntriesByType("navigation")[0];
  const isRepeatView =
    (navigation && navigation.type === "reload") || document.referrer === location.href;

  if (!isRepeatView) {
    document.querySelectorAll("[data-amp-page]").forEach(function (element) {
      const eventType = PAGE_EVENTS[element.dataset.ampPage];
      if (eventType) {
        amplitude.track(eventType, propsOf(element));
      }
    });
  }

  // Click events: tracked as the link is followed; the pagehide flush below sends them.
  document.addEventListener("click", function (clickEvent) {
    const link = clickEvent.target.closest("[data-amp-click]");
    const eventType = link && CLICK_EVENTS[link.dataset.ampClick];
    if (eventType) {
      amplitude.track(eventType, propsOf(link));
    }
  });

  // Every POST form: add the IDs as hidden fields, and track the form's event if it has one.
  document.addEventListener("submit", function (submitEvent) {
    const form = submitEvent.target;
    if (form.method.toLowerCase() !== "post") {
      return;
    }
    const ids = ampIds();
    setHiddenField(form, "amp_device_id", ids.deviceId);
    setHiddenField(form, "amp_session_id", ids.sessionId);

    const eventType = FORM_EVENTS[form.dataset.ampForm];
    if (eventType) {
      amplitude.track(eventType, propsOf(form));
    }
  });

  // A form submit loads a new page. Send anything still queued with sendBeacon as this page
  // goes away; whatever doesn't make it stays in localStorage and goes on the next page.
  window.addEventListener("pagehide", function () {
    amplitude.setTransport("beacon");
    amplitude.flush();
  });

  // --- 4. Survey reward callback -------------------------------------------------------------
  // The survey's thank-you button uses the "Run callback" action named claim_reward.

  window.engagement.addCallback("claim_reward", function () {
    window
      .pantryrunPost("/api/rewards/claim")
      .then(function (response) {
        return response.ok ? response.json() : Promise.reject(response.status);
      })
      .then(function (reward) {
        // One reward per member per 30 days: a repeat claim returns the same reward,
        // which may already have been used on an order.
        if (reward.used) {
          showToast(
            "You've already used this month's reward. You can earn a new one 30 days after it was issued.",
          );
        } else {
          showToast(
            `Your reward is ready: ${reward.description} on your next order. Code: ${reward.code}`,
          );
        }
      })
      .catch(function () {
        showToast("We couldn't add your reward. Please try again later.");
      });
  });

  function showToast(message) {
    const toast = document.createElement("div");
    toast.className = "toast amp-mask"; // the message contains a usable code
    toast.setAttribute("role", "status");
    toast.textContent = message;
    document.body.appendChild(toast);
    setTimeout(function () {
      toast.remove();
    }, 8000);
  }
})();
