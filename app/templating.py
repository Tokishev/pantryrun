"""One place that renders pages, so every page gets the CSRF token, the Amplitude settings and
any one-time message without each route remembering to pass them."""

from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app.auth import csrf_token
from app.config import settings

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")


def money(cents: int) -> str:
    """Format whole cents as dollars, e.g. 1299 -> "$12.99"."""
    return f"${cents / 100:,.2f}"


templates.env.filters["money"] = money
# A picture for each category, used on the home page and product cards (no image files needed).
templates.env.globals["category_icons"] = {
    "Produce": "🥬",
    "Meat and Seafood": "🐟",
    "Plant Protein": "🫘",
    "Pantry": "🥫",
    "Bakery": "🥖",
}
# base.html loads Amplitude only when a key is set, so tests and key-less dev runs send nothing.
templates.env.globals["amplitude_api_key"] = settings.amplitude_api_key
templates.env.globals["replay_sample_rate"] = settings.replay_sample_rate
templates.env.globals["app_env"] = settings.app_env


def render(request: Request, name: str, status_code: int = 200, **context):
    context["csrf_token"] = csrf_token(request)
    context["flash"] = request.session.pop("flash", None)  # shown once, then gone
    # True only on the first page after logout, so analytics.js resets identity exactly once.
    context["logged_out"] = request.session.pop("logged_out", False)
    context["cart_count"] = request.session.get("cart_count", 0)
    context["cart_bumped"] = request.session.pop("cart_bumped", False)
    return templates.TemplateResponse(request, name, context, status_code=status_code)
