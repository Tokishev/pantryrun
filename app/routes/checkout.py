"""Checkout: review, delivery slot, fake payment, the confirmation and its reward.

Guests can check out too. Members also pick one of their rewards from a drop-down at review.
Every member order earns a basket reward, shown on the confirmation page. There, members
outside the holdout also get a 1-5 star survey (Amplitude Guides and Surveys); a 5-star
rating offers 10% off a later order, claimed through POST /orders/<id>/reward. A guest's
orders are remembered in the session, so joining or logging in here attaches them.

Payment is fake. Only public test card numbers are accepted, and card details are never
stored or logged. The payment form comes pre-filled with a made-up address and a random test
card, so testing takes one click.
"""

import random
import secrets
from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select

from app.analytics.context import Amp
from app.auth import current_customer, require_customer
from app.db import DbSession
from app.models import DeliverySlot, Order, utcnow
from app.services.cart import cart_lines, get_cart_id
from app.services.discounts import (
    BASKET,
    SURVEY,
    can_earn_reward,
    chosen_discount,
    describe,
    issue_survey_reward,
    reward_for_order,
    unused_discounts,
)
from app.services.orders import CheckoutError, place_order, price_cart
from app.templating import render

router = APIRouter()

# Card networks' public test numbers. They can't be charged, so they're safe to pre-fill.
TEST_CARD_NUMBERS = (
    "4242424242424242",  # Visa
    "4000056655665556",  # Visa debit
    "5555555555554444",  # Mastercard
    "2223003122003222",  # Mastercard (2-series)
    "5200828282828210",  # Mastercard debit
    "6011111111111117",  # Discover
)
TEST_EXPIRY = "12/30"
TEST_CVC = "123"
STREETS = ("Maple Avenue", "Oak Street", "Harbor Road", "Willow Lane", "Cedar Court", "Elm Drive")
TOWNS = ("Testville", "Sampleton", "Demo Springs", "Mockford", "Fakesburg")
SLOT_DAYS_SHOWN = 7


def go_to(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=303)


def get_checkout_token(request: Request) -> str:
    """One token per cart. place_order() uses it to refuse a second order for the same cart."""
    if "checkout_token" not in request.session:
        request.session["checkout_token"] = secrets.token_urlsafe(16)
    return request.session["checkout_token"]


def totals(request: Request, db: DbSession, lines) -> dict:
    """Prices for the page, including the reward the member chose when it applies to this cart."""
    price = price_cart(db, current_customer(request, db), lines, request.session.get("discount_id"))
    return {
        "lines": lines,
        "subtotal": price.subtotal,
        "delivery_fee": price.delivery_fee,
        "discount_amount": price.discount_amount,
        "reward": describe(price.discount) if price.discount else None,
        "total": price.total,
    }


def slots_by_day(db: DbSession, today: date) -> list[tuple[date, list[DeliverySlot]]]:
    """Slots for the next week grouped by day, today first."""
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


def made_up_payment() -> dict:
    """A random fake address and test card for the payment form."""
    number = random.choice(TEST_CARD_NUMBERS)
    return {
        "prefill_address": (
            f"{random.randint(1, 999)} {random.choice(STREETS)}, {random.choice(TOWNS)}"
        ),
        "prefill_card": " ".join(number[i : i + 4] for i in range(0, 16, 4)),
        "prefill_expiry": TEST_EXPIRY,
        "prefill_cvc": TEST_CVC,
    }


def payment_error(card_number: str, card_expiry: str, card_cvc: str, address: str) -> str | None:
    """What's wrong with the payment form, or None if the order can be placed."""
    is_test_card = card_number.replace(" ", "") in TEST_CARD_NUMBERS
    if not (is_test_card and card_expiry.strip() and card_cvc.strip()):
        return "This demo only accepts public test cards, such as 4242 4242 4242 4242."
    if not address.strip():
        return "Enter a delivery address."
    return None


def delivery_page(request: Request, db: DbSession, error: str | None = None):
    """The slot page for anyone with a cart; with an error, a 400 re-render."""
    lines = cart_lines(db, get_cart_id(request))
    if not lines:
        return go_to("/cart")
    today = date.today()
    days = slots_by_day(db, today)
    return render(
        request,
        "delivery.html",
        status_code=400 if error else 200,
        days=days,
        today=today,
        same_day_available=any(
            not slot.is_full for day, slots in days if day == today for slot in slots
        ),
        error=error,
        **totals(request, db, lines),
    )


def payment_page(request: Request, db: DbSession, error: str | None = None):
    """The payment page once a slot is chosen; with an error, a 400 re-render."""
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
        **made_up_payment(),
        **totals(request, db, lines),
    )


# --- Routes ----------------------------------------------------------------------------------


@router.get("/checkout")
def checkout(request: Request, db: DbSession):
    lines = cart_lines(db, get_cart_id(request))
    if not lines:
        return go_to("/cart")
    customer = current_customer(request, db)
    get_checkout_token(request)
    if customer is None:  # a guest: no codes, and an invitation to join
        return render(
            request, "checkout.html", discounts=[], chosen=None, **totals(request, db, lines)
        )
    chosen = chosen_discount(db, customer, request.session.get("discount_id"))
    return render(
        request,
        "checkout.html",
        discounts=[(discount, describe(discount)) for discount in unused_discounts(db, customer)],
        chosen=chosen,
        **totals(request, db, lines),
    )


@router.post("/checkout/discount")
def choose_discount(request: Request, db: DbSession, discount_id: Annotated[str, Form()] = ""):
    """The checkout drop-down: use one of the member's rewards on this order, or none."""
    customer = require_customer(request, db)
    chosen = chosen_discount(db, customer, int(discount_id) if discount_id.isdigit() else None)
    if chosen is None:
        request.session.pop("discount_id", None)
    else:
        request.session["discount_id"] = chosen.id
    return go_to("/checkout")


@router.get("/checkout/delivery")
def delivery(request: Request, db: DbSession):
    return delivery_page(request, db)


@router.post("/checkout/delivery")
def choose_delivery(request: Request, db: DbSession, slot_id: Annotated[int, Form()]):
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
    customer = current_customer(request, db)  # None for a guest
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
            discount_id=request.session.get("discount_id"),
            guest_first_order=not request.session.get("guest_order_ids"),
        )
    except CheckoutError as problem:
        return payment_page(request, db, str(problem))

    # The cart is now an order: start fresh for the next one.
    request.session.pop("checkout_token", None)
    request.session.pop("slot_id", None)
    request.session.pop("discount_id", None)
    request.session["cart_count"] = 0
    if customer is None:  # remembered, so joining or logging in here attaches it
        request.session["guest_order_ids"] = [*request.session.get("guest_order_ids", []), order.id]
    return go_to(f"/orders/{order.id}")


def viewable_order(request: Request, db: DbSession, order_id: int) -> Order:
    """The order, if it belongs to the signed-in member or was placed as a guest here."""
    order = db.get(Order, order_id)
    customer = current_customer(request, db)
    if order is None:
        raise HTTPException(status_code=404)
    if customer is not None and order.customer_id == customer.id:
        return order
    if order.id in request.session.get("guest_order_ids", []):
        return order
    raise HTTPException(status_code=404)


def rewards_for(request: Request, db: DbSession, order: Order) -> dict:
    """What the confirmation page shows about this order's rewards: (discount, description)
    pairs, or None for a reward the order didn't earn."""
    customer = current_customer(request, db)
    if not can_earn_reward(order, customer):
        return {"basket_reward": None, "survey_reward": None}
    shown = {}
    for name, source in (("basket_reward", BASKET), ("survey_reward", SURVEY)):
        discount = reward_for_order(db, order, source)
        shown[name] = (discount, describe(discount)) if discount else None
    return shown


@router.get("/orders/{order_id}")
def confirmation(request: Request, db: DbSession, order_id: int):
    order = viewable_order(request, db, order_id)
    customer = current_customer(request, db)
    return render(
        request,
        "confirmation.html",
        order=order,
        slot=db.get(DeliverySlot, order.slot_id),
        is_member=customer is not None,
        holdout_group=customer.holdout_group if customer else False,
        **rewards_for(request, db, order),
    )


@router.post("/orders/{order_id}/reward")
def claim_reward(request: Request, db: DbSession, amp: Amp, order_id: int):
    """The survey's 5-star step: issue this order's 10% survey reward (Discount Issued).

    analytics.js calls this from the survey's claim_reward callback, with the CSRF token and
    the browser's IDs in headers. The app can't see the rating itself (answers go to
    Amplitude), so it trusts that only the 5-star step calls it; see the README."""
    customer = require_customer(request, db)
    order = viewable_order(request, db, order_id)
    if not can_earn_reward(order, customer):
        raise HTTPException(status_code=403, detail="Only members' own orders earn a reward.")
    discount = issue_survey_reward(db, customer, order, amp, utcnow())
    return JSONResponse({"code": discount.code, "description": describe(discount)})
