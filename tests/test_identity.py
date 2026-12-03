"""Identity: server events carry the loyalty ID plus the browser's device and session IDs."""

import json

from sqlalchemy import select

from app.analytics.context import parse_ids
from app.auth import LOYALTY_ID_PATTERN
from app.models import AnalyticsOutbox, Customer
from tests.helpers import csrf_from

EMAIL = "identity@example.test"
PASSWORD = "correct-horse-9"
BROWSER = {"amp_device_id": "browser-device-123", "amp_session_id": "1796000000000"}


def outbox(session):
    return session.scalars(select(AnalyticsOutbox).order_by(AnalyticsOutbox.id)).all()


def post_form(client, path, data):
    token = csrf_from(client.get(path).text)
    return client.post(path, data={**data, "csrf_token": token}, follow_redirects=False)


def test_sign_up_enqueues_profile_and_merge_event(client, session):
    post_form(
        client,
        "/signup?next=/checkout",
        {"email": EMAIL, "password": PASSWORD, "next": "/checkout", **BROWSER},
    )

    customer = session.scalar(select(Customer))
    identify, created = outbox(session)
    assert identify.event_type == "$identify"
    assert identify.user_properties["set"]["loyalty_member"] is True
    assert created.event_type == "Loyalty Account Created"
    assert created.insert_id == f"loyalty-account-created-{customer.id}"
    assert created.event_properties == {"signup_source": "checkout"}
    for row in (identify, created):
        assert LOYALTY_ID_PATTERN.match(row.user_id)
        assert row.user_id == customer.loyalty_id
        assert row.device_id == "browser-device-123"  # the anonymous browser: this merges it
        assert row.session_id == 1_796_000_000_000


def test_login_enqueues_signed_in_for_the_new_device(client, session):
    post_form(client, "/signup", {"email": EMAIL, "password": PASSWORD})
    client.cookies.clear()

    post_form(
        client, "/login", {"email": EMAIL, "password": PASSWORD, "amp_device_id": "other-device-9"}
    )

    signed_in = outbox(session)[-1]
    assert signed_in.event_type == "Signed In"
    assert signed_in.device_id == "other-device-9"
    assert signed_in.event_properties == {"method": "password"}


def test_wrong_password_enqueues_nothing(client, session):
    post_form(client, "/signup", {"email": EMAIL, "password": PASSWORD})
    before = len(outbox(session))
    client.cookies.clear()

    post_form(client, "/login", {"email": EMAIL, "password": "wrong-password"})

    assert len(outbox(session)) == before


def test_no_email_in_any_outbox_row(client, session):
    post_form(client, "/signup", {"email": EMAIL, "password": PASSWORD, **BROWSER})
    client.cookies.clear()
    post_form(client, "/login", {"email": EMAIL, "password": PASSWORD, **BROWSER})

    rows = outbox(session)
    assert rows
    for row in rows:
        payload = json.dumps(
            [row.user_id, row.device_id, row.event_properties, row.user_properties]
        )
        assert EMAIL not in payload


def test_bad_ids_from_the_browser_are_dropped():
    assert parse_ids("abc", "not-a-number").device_id is None
    assert parse_ids("abc", "not-a-number").session_id is None
    assert parse_ids("x" * 200, "123").device_id is None
    assert parse_ids("good-device", "1796000000000").session_id == 1_796_000_000_000
