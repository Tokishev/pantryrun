"""Accounts and request safety: password hashing, the login session, loyalty IDs and CSRF.

The session is Starlette's signed cookie (HttpOnly, SameSite=Lax). It holds only IDs, never
the email or password.
"""

import random
import re
import secrets
from urllib.parse import quote

from fastapi import HTTPException, Request
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Customer

# Argon2, the algorithm pwdlib recommends.
password_hasher = PasswordHash.recommended()

HOLDOUT_SHARE = 0.10  # share of members who never see the survey (the control group)
LOYALTY_ID_PATTERN = re.compile(r"^pr_[0-9a-f]{12}$")
MIN_PASSWORD_LENGTH = 8
DEMO_EMAIL_DOMAIN = "@example.test"  # a reserved test domain: no real inbox can exist
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

_rng = random.Random()


# --- Passwords and customers -------------------------------------------------------------


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return password_hasher.verify(password, password_hash)


def new_loyalty_id() -> str:
    """The Amplitude user ID: random, stable for life, never derived from the email."""
    return "pr_" + secrets.token_hex(6)  # 6 random bytes = 12 hex characters


def pick_holdout(rng: random.Random = _rng) -> bool:
    return rng.random() < HOLDOUT_SHARE


def validate_signup(email: str, password: str) -> str | None:
    """Return an error message for the form, or None if the input is acceptable."""
    if "@" not in email or "." not in email.split("@")[-1]:
        return "Enter a valid email address."
    if not email.endswith(DEMO_EMAIL_DOMAIN):
        # Fake data only: nobody types a real address into the demo.
        return f"This is a demo store. Use a made-up address ending in {DEMO_EMAIL_DOMAIN}."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Use at least {MIN_PASSWORD_LENGTH} characters for your password."
    return None


def create_customer(db: Session, email: str, password: str) -> Customer:
    customer = Customer(
        loyalty_id=new_loyalty_id(),
        email=email,
        password_hash=hash_password(password),
        holdout_group=pick_holdout(),
    )
    db.add(customer)
    db.flush()  # assigns customer.id without committing, so the caller controls the transaction
    return customer


def authenticate(db: Session, email: str, password: str) -> Customer | None:
    customer = db.scalar(select(Customer).where(Customer.email == email))
    if customer is None or not verify_password(password, customer.password_hash):
        return None
    return customer


# --- Login session -----------------------------------------------------------------------


def log_in(request: Request, customer: Customer) -> None:
    request.session["customer_id"] = customer.id
    request.session["loyalty_id"] = customer.loyalty_id
    request.session["csrf"] = secrets.token_urlsafe(32)  # fresh token for the new login


def log_out(request: Request) -> None:
    request.session.clear()
    request.session["logged_out"] = True  # tells the next page to reset browser analytics


def current_customer(request: Request, db: Session) -> Customer | None:
    customer_id = request.session.get("customer_id")
    if customer_id is None:
        return None
    return db.get(Customer, customer_id)


def require_customer(request: Request, db: Session) -> Customer:
    """For members-only pages: send anyone signed out to log in, then back here."""
    customer = current_customer(request, db)
    if customer is None:
        login_url = "/login?next=" + quote(request.url.path)
        raise HTTPException(status_code=303, headers={"Location": login_url})
    return customer


# --- CSRF (synchronizer token: one random token per session) ------------------------------


def csrf_token(request: Request) -> str:
    """The token templates put in forms and pages send as an X-CSRF-Token header."""
    if "csrf" not in request.session:
        request.session["csrf"] = secrets.token_urlsafe(32)
    return request.session["csrf"]


async def verify_csrf(request: Request) -> None:
    """App-wide dependency: reject any state-changing request without the session's token."""
    if request.method not in UNSAFE_METHODS:
        return
    sent = request.headers.get("X-CSRF-Token")
    if sent is None:
        form = await request.form()
        sent = form.get("csrf_token")
    expected = request.session.get("csrf")
    if not expected or not isinstance(sent, str) or not secrets.compare_digest(sent, expected):
        raise HTTPException(status_code=403, detail="Invalid or missing CSRF token.")


def safe_next(path: str) -> str:
    """Only allow redirects to our own pages, never to another site."""
    if path.startswith("/") and not path.startswith("//") and "\\" not in path:
        return path
    return "/"
