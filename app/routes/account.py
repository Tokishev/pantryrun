"""PantryRun Perks accounts: sign up, log in, log out.

Joining or logging in also takes over the orders this browser placed as a guest, so they
count for the member's segments. In Amplitude, the same browser's device ID already ties
those orders to the new profile.
"""

from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from app.analytics import events
from app.analytics.context import Amp
from app.analytics.outbox import enqueue
from app.auth import (
    authenticate,
    create_customer,
    log_in,
    log_out,
    require_customer,
    safe_next,
    validate_signup,
)
from app.db import DbSession
from app.models import Customer, Discount, utcnow
from app.services.discounts import describe
from app.services.orders import attach_guest_orders
from app.services.segments import refresh_segments
from app.templating import render

router = APIRouter()


@router.get("/signup")
def signup_page(request: Request, next: str = "/"):
    return render(request, "signup.html", next=safe_next(next), error=None, email="")


@router.post("/signup")
def signup(
    request: Request,
    email: Annotated[str, Form()],
    password: Annotated[str, Form()],
    db: DbSession,
    amp: Amp,
    next: Annotated[str, Form()] = "/",
):
    email = email.strip().lower()
    error = validate_signup(email, password)
    if error is None and db.scalar(select(Customer).where(Customer.email == email)):
        error = "That email already has an account. Log in instead."
    if error:
        return render(
            request, "signup.html", status_code=400, next=safe_next(next), error=error, email=email
        )

    customer = create_customer(db, email, password)
    attached = attach_guest_orders(db, customer, request.session.pop("guest_order_ids", []))
    # Where they joined: at checkout, after a guest order, or from the header.
    source = "header"
    if safe_next(next).startswith("/checkout"):
        source = "checkout"
    elif safe_next(next).startswith("/orders/"):
        source = "order_confirmation"
    # The account and its analytics events commit together.
    enqueue(
        db,
        events.member_profile(customer, amp),
        events.loyalty_account_created(customer, amp, signup_source=source),
    )
    db.commit()
    if attached:
        refresh_segments(db, customer, amp, utcnow(), after_order=True)
    log_in(request, customer)
    # 303 turns the POST into a GET, so refreshing the next page can't resubmit the form.
    return RedirectResponse(safe_next(next), status_code=303)


@router.get("/login")
def login_page(request: Request, next: str = "/"):
    return render(request, "login.html", next=safe_next(next), error=None, email="")


@router.post("/login")
def login(
    request: Request,
    email: Annotated[str, Form()],
    password: Annotated[str, Form()],
    db: DbSession,
    amp: Amp,
    next: Annotated[str, Form()] = "/",
):
    email = email.strip().lower()
    customer = authenticate(db, email, password)
    if customer is None:
        error = "That email and password don't match an account."
        return render(
            request, "login.html", status_code=400, next=safe_next(next), error=error, email=email
        )

    attached = attach_guest_orders(db, customer, request.session.pop("guest_order_ids", []))
    enqueue(db, events.signed_in(customer, amp))
    db.commit()
    if attached:
        refresh_segments(db, customer, amp, utcnow(), after_order=True)
    log_in(request, customer)
    return RedirectResponse(safe_next(next), status_code=303)


@router.post("/logout")
def logout(request: Request):
    log_out(request)
    return RedirectResponse("/", status_code=303)


@router.get("/rewards")
def rewards(request: Request, db: DbSession):
    customer = require_customer(request, db)
    discounts = db.scalars(
        select(Discount)
        .where(Discount.customer_id == customer.id)
        .order_by(Discount.issued_at.desc())
    ).all()
    rewards = [(discount, describe(discount)) for discount in discounts]
    return render(request, "rewards.html", rewards=rewards)
