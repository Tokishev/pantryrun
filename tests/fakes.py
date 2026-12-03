"""A stand-in for the Amplitude Python SDK client, so tests never send real events.

It behaves like the real client where it matters: it deep-copies each event (the real SDK
does this before sending), then calls the client-level callback with a chosen status code.
"""

import copy
from types import SimpleNamespace

from amplitude import IdentifyEvent


class FakeAmplitude:
    def __init__(self, code: int = 200):
        self.code = code
        self.sent = []
        self.configuration = SimpleNamespace(callback=None)

    def track(self, event) -> None:
        sent = copy.deepcopy(event)  # fails, like the real SDK, if an event can't be copied
        self.sent.append(sent)
        if self.configuration.callback:
            self.configuration.callback(sent, self.code, "fake response")

    def identify(self, identify, event_options) -> None:
        event = IdentifyEvent(user_properties=identify.user_properties)
        event.load_event_options(event_options)
        self.track(event)

    def shutdown(self) -> None:
        pass
