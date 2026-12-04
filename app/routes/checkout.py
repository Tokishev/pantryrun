"""Checkout: members-only gate, review, delivery slot, fake payment, and the confirmation.

Payment is fake. Only the public test card number is accepted, and card details are never
stored or logged.
"""

import secrets
from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from app.analytics.context import Amp
from app.auth import current_customer, require_customer
from app.db import DbSession
from app.models import DeliverySlot, Order
from app.services.cart import cart_lines, get_cart_id
from app.services.discounts import describe
from app.services.orders import CheckoutError, place_order, price_cart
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
        "lines": lines,
        "subtotal": price.subtotal,
        "delivery_fee": price.delivery_fee,
        "discount_amount": price.discount_amount,
        "reward": describe(price.discount) if price.discount else None,
        "total": price.total,
    }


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


def bookable(slot: DeliverySlot | None) -> bool:
    return slot is not None and not slot.is_full and slot.slot_date >= date.today()


def payment_error(card_number: str, card_expiry: str, card_cvc: str, address: str) -> str | None:
    """What's wrong with the payment form, or None if the order can be placed."""
    is_test_card = card_number.replace(" ", "") == TEST_CARD_NUMBER
    if not (is_test_card and card_expiry.strip() and card_cvc.strip()):
        return "This demo only accepts the test card 4242 4242 4242 4242."
    if not address.strip():
        return "Enter a delivery address."
    return None


def delivery_page(request: Request, db: DbSession, error: str | None = None):
    """The slot page for a signed-in member with a cart; with an error, a 400 re-render."""
    require_customer(request, db)
    lines = cart_lines(db, get_cart_id(request))
    if not lines:
        return go_to("/cart")
    today = date.today()
    return render(
        request,
        "delivery.html",
        status_code=400 if error else 200,
        days=slots_by_day(db, today),
        today=today,
        error=error,
        **totals(request, db, lines),
    )


def payment_page(request: Request, db: DbSession, error: str | None = None):
    """The payment page once a slot is chosen; with an error, a 400 re-render."""
    require_customer(request, db)
    lines = cart_lines(db, get_cart_id(request))
    slot = db.get(DeliverySlot, request.session.get("slot_id", 0))
    if not lines:
        return go_to("/cart")
    if slot is None:
        return go_to("/checkout/delivery")
    return render(
        request,
        "payment.html",
        status_code=400 if error else 200,
        slot=slot,
        checkout_token=get_checkout_token(request),
        error=error,
        **totals(request, db, lines),
    )


# --- Routes ----------------------------------------------------------------------------------


@router.get("/checkout")
def checkout(request: Request, db: DbSession):
    lines = cart_lines(db, get_cart_id(request))
    if not lines:
        return go_to("/cart")
    if current_customer(request, db) is None:
        return render(request, "checkout_gate.html")
    get_checkout_token(request)
    return render(request, "checkout.html", **totals(request, db, lines))


@router.get("/checkout/delivery")
def delivery(request: Request, db: DbSession):
    return delivery_page(request, db)


@router.post("/checkout/delivery")
def choose_delivery(request: Request, db: DbSession, slot_id: Annotated[int, Form()]):
    require_customer(request, db)
    slot = db.get(DeliverySlot, slot_id)
    if not bookable(slot):
        return delivery_page(request, db, "That slot is full. Please choose another one.")
    request.session["slot_id"] = slot.id
    return go_to("/checkout/payment")


@router.get("/checkout/payment")
def payment(request: Request, db: DbSession):
    return payment_page(request, db)


@router.post("/checkout/place")
def place(
    request: Request,
    db: DbSession,
    amp: Amp,
    checkout_token: Annotated[str, Form()],
    delivery_address: Annotated[str, Form()],
    card_number: Annotated[str, Form()],
    card_expiry: Annotated[str, Form()],
    card_cvc: Annotated[str, Form()],
):
    customer = require_customer(request, db)
    error = payment_error(card_number, card_expiry, card_cvc, delivery_address)
    if error:
        return payment_page(request, db, error)
    try:
        order = place_order(
            db,
            customer=customer,
            cart_id=get_cart_id(request),
            slot_id=request.session.get("slot_id", 0),
            checkout_token=checkout_token,
            delivery_address=delivery_address.strip(),
            today=date.today(),
            amp=amp,
        )
    except CheckoutError as problem:
        return payment_page(request, db, str(problem))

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
