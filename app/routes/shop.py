"""Shopping pages: home, search, browse by category, and the cart."""

from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import or_, select

from app.auth import safe_next
from app.db import DbSession
from app.models import CATEGORIES, Product
from app.services.cart import (
    add_to_cart,
    cart_lines,
    get_cart_id,
    remember_count,
    set_quantity,
    subtotal_cents,
)
from app.services.orders import FREE_DELIVERY_FROM_CENTS, delivery_fee_cents
from app.templating import render

router = APIRouter()


def this_page(request: Request) -> str:
    """The current path and query, so a form can send the shopper back here."""
    query = request.url.query
    return request.url.path + (f"?{query}" if query else "")


@router.get("/")
def home(request: Request):
    return render(request, "home.html", categories=CATEGORIES)


@router.get("/search")
def search(request: Request, db: DbSession, q: str = ""):
    term = q.strip()
    products = []
    if term:
        pattern = f"%{term}%"
        query = (
            select(Product)
            .where(or_(Product.name.ilike(pattern), Product.brand.ilike(pattern)))
            .order_by(Product.name)
        )
        products = list(db.scalars(query))
    return render(
        request,
        "products.html",
        heading=f'Results for "{term}"' if term else "Search",
        products=products,
        query=term,
        source="search",
        here=this_page(request),
    )


@router.get("/products")
def browse(request: Request, db: DbSession, category: str = ""):
    query = select(Product).order_by(Product.category, Product.name)
    if category in CATEGORIES:
        query = query.where(Product.category == category)
    return render(
        request,
        "products.html",
        heading=category if category in CATEGORIES else "All groceries",
        list_category=category if category in CATEGORIES else "all",
        products=list(db.scalars(query)),
        query="",
        source="browse",
        here=this_page(request),
    )


@router.post("/cart/add")
def cart_add(
    request: Request,
    db: DbSession,
    product_id: Annotated[int, Form()],
    next: Annotated[str, Form()] = "/cart",
):
    product = db.get(Product, product_id)
    if product is not None:
        add_to_cart(db, get_cart_id(request), product.id)
        remember_count(request, db)
        request.session["cart_bumped"] = True  # the badge pops once on the next page
        request.session["flash"] = f"Added {product.name} to your cart."
    return RedirectResponse(safe_next(next), status_code=303)


@router.post("/cart/update")
def cart_update(
    request: Request,
    db: DbSession,
    product_id: Annotated[int, Form()],
    quantity: Annotated[int, Form()],
):
    set_quantity(db, get_cart_id(request), product_id, quantity)
    remember_count(request, db)
    return RedirectResponse("/cart", status_code=303)


@router.get("/cart")
def cart(request: Request, db: DbSession):
    lines = cart_lines(db, get_cart_id(request))
    subtotal = subtotal_cents(lines)
    return render(
        request,
        "cart.html",
        lines=lines,
        subtotal=subtotal,
        delivery_fee=delivery_fee_cents(subtotal),
        free_delivery_from=FREE_DELIVERY_FROM_CENTS,
    )
