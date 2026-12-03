"""Small helpers that act like a shopper's browser in tests."""

import re

from fastapi.testclient import TestClient


def csrf_from(html: str) -> str:
    """Pull the CSRF token out of a rendered form, the way a browser would submit it."""
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def sign_up(client: TestClient, email: str, password: str = "correct-horse-9"):
    token = csrf_from(client.get("/signup").text)
    return client.post(
        "/signup",
        data={"email": email, "password": password, "csrf_token": token},
        follow_redirects=False,
    )


def log_in(client: TestClient, email: str, password: str):
    token = csrf_from(client.get("/login").text)
    return client.post(
        "/login",
        data={"email": email, "password": password, "csrf_token": token},
        follow_redirects=False,
    )
