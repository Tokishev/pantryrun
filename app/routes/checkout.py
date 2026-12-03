"""Checkout: members-only gate, delivery slot, fake payment, and the order confirmation.

Payment is fake. Only the public test card number is accepted, and card details are never
stored or logged.
"""

import secrets
from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.analytics.context import Amp
from app.auth import current_customer, require_customer
from app.db import DbSession
from app.models import DeliverySlot, Order
from app.services.cart import cart_lines, get_cart_id
from app.services.discounts import describe
from app.services.orders import CheckoutError, place_order, price_cart
from app.services.segments import refresh_after_order
from app.templating import render

router = APIRouter()

TEST_CARD_NUMBER = "4242424242424242"
SLOT_DAYS_SHOWN = 7


def go_to(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=303)


def get_checkout_token(request: Request) -> str:
    """One token per cart. place_order() uses it to refuse a second order for the same cart."""
    if "checkout_token" not in request.session:
        request.session["checkout_token"] = secrets.token_urlsafe(16)
    return request.session["checkout_token"]


def totals(request: Request, db: DbSession, lines) -> dict:
    """Prices for the page, including the member's reward when it applies to this cart."""
    price = price_cart(db, current_customer(request, db), lines)
    return {
        "subtotal": price.subtotal,
        "delivery_fee": price.delivery_fee,
        "discount_amount": price.discount_amount,
        "reward": describe(price.discount) if price.discount else None,
        "total": price.total,
    }


@router.get("/checkout")
def checkout(request: Request, db: DbSession):
    lines = cart_lines(db, get_cart_id(request))
    if not lines:
        return go_to("/cart")
    if current_customer(request, db) is None:
        return render(request, "checkout_gate.html")
    get_checkout_token(request)
    return render(request, "checkout.html", lines=lines, **totals(request, db, lines))


def slots_by_day(db: DbSession, today: date) -> list[tuple[date, list[DeliverySlot]]]:
    """Slots for the next week grouped by day, today first (the planted same-day flaw)."""
    last_day = today + timedelta(days=SLOT_DAYS_SHOWN - 1)
    query = (
        select(DeliverySlot)
        .where(DeliverySlot.slot_date >= today, DeliverySlot.slot_date <= last_day)
        .order_by(DeliverySlot.slot_date, DeliverySlot.slot_window)
    )
    days: dict[date, list[DeliverySlot]] = {}
    for slot in db.scalars(query):
        days.setdefault(slot.slot_date, []).append(slot)
    return list(days.items())


def render_delivery(request: Request, db: DbSession, lines, error=None, status_code=200):
    today = date.today()
    return render(
        request,
        "delivery.html",
        status_code=status_code,
        days=slots_by_day(db, today),
        today=today,
        error=error,
        **totals(request, db, lines),
    )


@router.get("/checkout/delivery")
def delivery(request: Request, db: DbSession):
    require_customer(request, db)
    lines = cart_lines(db, get_cart_id(request))
    if not lines:
        return go_to("/cart")
    return render_delivery(request, db, lines)


@router.post("/checkout/delivery")
def choose_delivery(request: Request, db: DbSession, slot_id: Annotated[int, Form()]):
    require_customer(request, db)
    lines = cart_lines(db, get_cart_id(request))
    if not lines:
        return go_to("/cart")
    slot = db.get(DeliverySlot, slot_id)
    if slot is None or slot.is_full or slot.slot_date < date.today():
        error = "That slot is full. Please choose another one."
        return render_delivery(request, db, lines, error=error, status_code=400)
    request.session["slot_id"] = slot.id
    return go_to("/checkout/payment")


def render_payment(request: Request, db: DbSession, lines, slot, error=None, status_code=200):
    return render(
        request,
        "payment.html",
        status_code=status_code,
        lines=lines,
        slot=slot,
        checkout_token=get_checkout_token(request),
        error=error,
        **totals(request, db, lines),
    )


@router.get("/checkout/payment")
def payment(request: Request, db: DbSession):
    require_customer(request, db)
    lines = cart_lines(db, get_cart_id(request))
    slot = db.get(DeliverySlot, request.session.get("slot_id", 0))
    if not lines:
        return go_to("/cart")
    if slot is None:
        return go_to("/checkout/delivery")
    return render_payment(request, db, lines, slot)


@router.post("/checkout/place")
def place(
    request: Request,
    db: DbSession,
    checkout_token: Annotated[str, Form()],
    delivery_address: Annotated[str, Form()],
    card_number: Annotated[str, Form()],
    card_expiry: Annotated[str, Form()],
    card_cvc: Annotated[str, Form()],
    amp: Amp,
    background: BackgroundTasks,
):
    customer = require_customer(request, db)
    slot_id = request.session.get("slot_id", 0)
    card_digits = card_number.replace(" ", "")
    error = None
    if card_digits != TEST_CARD_NUMBER or not card_expiry.strip() or not card_cvc.strip():
        error = "This demo only accepts the test card 4242 4242 4242 4242."
    elif not delivery_address.strip():
        error = "Enter a delivery address."

    if error is None:
        try:
            order, created = place_order(
                db,
                customer=customer,
                cart_id=get_cart_id(request),
                slot_id=slot_id,
                checkout_token=checkout_token,
                delivery_address=delivery_address.strip(),
                today=date.today(),
                amp=amp,
            )
        except CheckoutError as problem:
            error = str(problem)

    if error is not None:
        lines = cart_lines(db, get_cart_id(request))
        slot = db.get(DeliverySlot, slot_id)
        if not lines or slot is None:
            return go_to("/checkout")
        return render_payment(request, db, lines, slot, error=error, status_code=400)

    if created:
        # Re-score loyalty segments after the response is sent, so checkout never waits.
        # It opens its own session on the same database this request used.
        same_database = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
        background.add_task(refresh_after_order, same_database, customer.id, amp)

    # The cart is now an order: start fresh for the next one.
    request.session.pop("checkout_token", None)
    request.session.pop("slot_id", None)
    return go_to(f"/orders/{order.id}")


@router.get("/orders/{order_id}")
def confirmation(request: Request, db: DbSession, order_id: int):
    customer = require_customer(request, db)
    order = db.get(Order, order_id)
    if order is None or order.customer_id != customer.id:
        raise HTTPException(status_code=404)
    slot = db.get(DeliverySlot, order.slot_id)
    return render(
        request,
        "confirmation.html",
        order=order,
        slot=slot,
        holdout_group=customer.holdout_group,
    )
