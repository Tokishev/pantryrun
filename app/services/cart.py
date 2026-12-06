"""The shopping cart. A cart is keyed by a random ID kept in the visitor's session, so the same
cart follows them from anonymous browsing through sign-up to checkout."""

import secrets

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CartItem


def get_cart_id(request: Request) -> str:
    if "cart_id" not in request.session:
        request.session["cart_id"] = secrets.token_hex(16)
    return request.session["cart_id"]


def cart_lines(db: Session, cart_id: str) -> list[CartItem]:
    query = select(CartItem).where(CartItem.cart_id == cart_id).order_by(CartItem.id)
    return list(db.scalars(query))


def add_to_cart(db: Session, cart_id: str, product_id: int) -> CartItem:
    """Add one unit, or one more unit if the product is already in the cart."""
    line = db.scalar(
        select(CartItem).where(CartItem.cart_id == cart_id, CartItem.product_id == product_id)
    )
    if line is None:
        line = CartItem(cart_id=cart_id, product_id=product_id, quantity=0)
        db.add(line)
    line.quantity += 1
    db.commit()
    return line


def set_quantity(db: Session, cart_id: str, product_id: int, quantity: int) -> None:
    """Change a line's quantity; zero or less removes it."""
    line = db.scalar(
        select(CartItem).where(CartItem.cart_id == cart_id, CartItem.product_id == product_id)
    )
    if line is None:
        return
    if quantity <= 0:
        db.delete(line)
    else:
        line.quantity = quantity
    db.commit()


def remember_count(request: Request, db: Session) -> None:
    """Keep the header's cart badge in step: total units in the cart, saved in the session."""
    lines = cart_lines(db, get_cart_id(request))
    request.session["cart_count"] = sum(line.quantity for line in lines)


def subtotal_cents(lines: list[CartItem]) -> int:
    return sum(line.quantity * line.product.price_cents for line in lines)
