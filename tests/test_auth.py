"""Accounts, sessions and CSRF."""

import json
import random

from sqlalchemy import select

from app.auth import (
    LOYALTY_ID_PATTERN,
    hash_password,
    new_loyalty_id,
    pick_holdout,
    safe_next,
    verify_password,
)
from app.models import AnalyticsOutbox, Customer
from tests.helpers import csrf_from, log_in, sign_up

EMAIL = "shopper1@example.test"
PASSWORD = "correct-horse-9"


def test_password_is_hashed_with_argon2_and_verifies():
    hashed = hash_password(PASSWORD)
    assert hashed.startswith("$argon2")
    assert PASSWORD not in hashed
    assert verify_password(PASSWORD, hashed)
    assert not verify_password("wrong-password", hashed)


def test_loyalty_id_is_pr_plus_12_hex():
    ids = {new_loyalty_id() for _ in range(100)}
    assert len(ids) == 100
    assert all(LOYALTY_ID_PATTERN.match(loyalty_id) for loyalty_id in ids)


def test_holdout_is_about_ten_percent():
    rng = random.Random(7)
    share = sum(pick_holdout(rng) for _ in range(10_000)) / 10_000
    assert 0.09 < share < 0.11


def test_sign_up_creates_member_and_logs_in(client, session):
    response = sign_up(client, EMAIL)

    assert response.status_code == 303
    customer = session.scalar(select(Customer).where(Customer.email == EMAIL))
    assert LOYALTY_ID_PATTERN.match(customer.loyalty_id)
    assert customer.password_hash != PASSWORD
    assert f'data-user-id="{customer.loyalty_id}"' in client.get("/").text


def test_session_cookie_is_httponly_and_samesite_lax(client):
    response = sign_up(client, EMAIL)
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert EMAIL not in cookie


def test_duplicate_email_is_rejected(client):
    sign_up(client, EMAIL)
    client.cookies.clear()
    response = sign_up(client, EMAIL)
    assert response.status_code == 400


def test_wrong_password_fails(client):
    sign_up(client, EMAIL)
    client.cookies.clear()

    response = log_in(client, EMAIL, "not-the-password")

    assert response.status_code == 400
    assert "data-user-id" not in client.get("/").text


def test_right_password_logs_in_and_logout_clears_it(client):
    sign_up(client, EMAIL)
    client.cookies.clear()

    assert log_in(client, EMAIL, PASSWORD).status_code == 303
    page = client.get("/").text
    assert "data-user-id" in page

    client.post("/logout", data={"csrf_token": csrf_from(page)})
    assert "data-user-id" not in client.get("/").text


def test_post_without_csrf_token_is_refused(client):
    client.get("/signup")
    response = client.post("/signup", data={"email": EMAIL, "password": PASSWORD})
    assert response.status_code == 403


def test_csrf_token_is_accepted_in_header(client):
    token = csrf_from(client.get("/signup").text)
    response = client.post(
        "/signup",
        data={"email": EMAIL, "password": PASSWORD},
        headers={"X-CSRF-Token": token},
        follow_redirects=False,
    )
    assert response.status_code == 303


def test_redirects_stay_on_our_site():
    assert safe_next("/checkout") == "/checkout"
    assert safe_next("//evil.example") == "/"
    assert safe_next("https://evil.example") == "/"
    assert safe_next("/\\evil.example") == "/"


def test_no_email_in_any_analytics_payload(client, session):
    """Sign-up and login write outbox rows; none of them may carry the email."""
    sign_up(client, EMAIL)
    client.cookies.clear()
    log_in(client, EMAIL, PASSWORD)

    for row in session.scalars(select(AnalyticsOutbox)):
        payload = json.dumps(
            [row.user_id, row.device_id, row.event_properties, row.user_properties]
        )
        assert EMAIL not in payload


def test_only_made_up_example_test_addresses_can_sign_up(client, session):
    response = sign_up(client, "someone@gmail.com")
    assert response.status_code == 400
    assert "@example.test" in response.text
    assert session.scalar(select(Customer)) is None
