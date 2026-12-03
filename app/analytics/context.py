"""Reads the browser's Amplitude device ID and session ID from a request.

analytics.js sends them as hidden form fields (amp_device_id, amp_session_id) or as headers
(X-Amp-Device-Id, X-Amp-Session-Id). Server events copy them, so the first server event with
both a user ID and this device ID merges the anonymous browsing into the loyalty profile, and
server events land in the same session and replay as the browser events.
"""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

MIN_DEVICE_ID_LENGTH = 5  # Amplitude's default minimum ID length
MAX_DEVICE_ID_LENGTH = 100


@dataclass(frozen=True)
class AmpIds:
    device_id: str | None = None
    session_id: int | None = None


def parse_ids(device_id: str | None, session_id: str | None) -> AmpIds:
    """Keep only values that look right; a bad value is dropped, never sent to Amplitude."""
    device = (device_id or "").strip()
    if not MIN_DEVICE_ID_LENGTH <= len(device) <= MAX_DEVICE_ID_LENGTH:
        device = None
    session = (session_id or "").strip()
    session_ms = int(session) if session.isdigit() else None
    return AmpIds(device_id=device, session_id=session_ms)


async def amp_ids(request: Request) -> AmpIds:
    """FastAPI dependency: headers first (fetch calls), then form fields (form posts)."""
    device = request.headers.get("X-Amp-Device-Id")
    session = request.headers.get("X-Amp-Session-Id")
    if device is None and request.method == "POST":
        form = await request.form()  # Starlette caches the form, so routes can still read it
        device = form.get("amp_device_id")
        session = form.get("amp_session_id")
    return parse_ids(device, session)


# Use as a route parameter type: `amp: Amp`.
Amp = Annotated[AmpIds, Depends(amp_ids)]
