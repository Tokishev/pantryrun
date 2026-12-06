"""What the server gives analytics.js: script tags, identity flags and event data on pages.

The JavaScript itself runs in a real browser; these tests check the HTML it depends on.
"""

import json
import re
from datetime import date

import pytest

from app.templating import templates
from scripts.seed import seed
from tests.helpers import csrf_from, sign_up

TEST_KEY = "test0000000000000000000000000000"


@pytest.fixture
def with_key(monkeypatch):
    monkeypatch.setitem(templates.env.globals, "amplitude_api_key", TEST_KEY)


def amp_props(html: str, marker: str) -> dict:
    """Read the JSON in data-amp-props on the element that carries `marker`."""
    match = re.search(marker + r"""[^>]*data-amp-props='([^']*)'""", html)
    return json.loads(match.group(1).replace("&#34;", '"'))


def test_no_amplitude_scripts_without_a_key(client):
    assert "cdn.amplitude.com" not in client.get("/").text


def test_scripts_load_in_order_without_async(client, with_key):
    html = client.get("/").text
    unified = html.index(f"https://cdn.amplitude.com/script/{TEST_KEY}.js")
    engagement = html.index(f"https://cdn.amplitude.com/script/{TEST_KEY}.engagement.js")
    ours = html.index("/static/js/analytics.js")
    assert unified < engagement < ours
    assert "async" not in html


def test_logged_out_flag_appears_once_after_logout(client):
    sign_up(client, "flag@example.test")
    # The client follows the logout redirect, like a browser: the page it lands on has the flag.
    landing = client.post("/logout", data={"csrf_token": csrf_from(client.get("/").text)})

    assert "data-logged-out" in landing.text
    assert "data-logged-out" not in client.get("/").text


def test_search_page_carries_product_searched_data(client, session):
    seed(session, date.today())
    html = client.get("/search", params={"q": "tofu"}).text

    assert 'data-amp-page="search-results"' in html
    assert amp_props(html, 'data-amp-page="search-results"') == {
        "search_term": "tofu",
        "results_count": 1,
    }


def test_category_page_carries_product_list_viewed_data(client, session):
    seed(session, date.today())
    html = client.get("/products", params={"category": "Bakery"}).text

    assert amp_props(html, 'data-amp-page="product-list"') == {
        "category": "Bakery",
        "results_count": 8,
    }


def test_all_products_page_reports_category_all(client, session):
    seed(session, date.today())
    html = client.get("/products").text
    assert amp_props(html, 'data-amp-page="product-list"')["category"] == "all"


def test_cart_checkout_link_carries_checkout_started_data(client, session):
    seed(session, date.today())
    page = client.get("/products").text
    tofu_id = re.search(r'name="product_id" value="(\d+)"', page).group(1)
    client.post("/cart/add", data={"product_id": tofu_id, "csrf_token": csrf_from(page)})

    props = amp_props(client.get("/cart").text, 'data-amp-click="start-checkout"')

    assert props["item_count"] == 1
    assert props["is_member"] is False  # a guest, who can check out as they are


def test_checkout_review_page_no_longer_fires_checkout_started(client, session):
    seed(session, date.today())
    sign_up(client, "review@example.test")
    page = client.get("/products").text
    product_id = re.search(r'name="product_id" value="(\d+)"', page).group(1)
    client.post("/cart/add", data={"product_id": product_id, "csrf_token": csrf_from(page)})

    assert "data-amp-page" not in client.get("/checkout").text


def test_delivery_page_carries_delivery_options_viewed_data(client, session):
    seed(session, date.today())
    sign_up(client, "slots@example.test")
    page = client.get("/products").text
    product_id = re.search(r'name="product_id" value="(\d+)"', page).group(1)
    client.post("/cart/add", data={"product_id": product_id, "csrf_token": csrf_from(page)})

    props = amp_props(client.get("/checkout/delivery").text, 'data-amp-page="delivery-options"')

    assert props["same_day_available"] is False  # the seed books every same-day slot
    assert props["delivery_fee"] == 7.99  # one item is under the $50 free-delivery line


def cart_badge(html: str) -> tuple[str, int]:
    """The header badge's class and number."""
    match = re.search(r'<span class="(cart-count[^"]*)"[^>]*>(\d+)</span>', html)
    return match.group(1), int(match.group(2))


def test_cart_badge_counts_units_in_the_cart(client, session):
    seed(session, date.today())
    page = client.get("/products").text
    assert cart_badge(page) == ("cart-count", 0)  # 0 by default

    product_id = re.search(r'name="product_id" value="(\d+)"', page).group(1)
    for _ in range(2):
        landing = client.post(
            "/cart/add",
            data={"product_id": product_id, "csrf_token": csrf_from(page), "next": "/products"},
        ).text

    assert cart_badge(landing) == ("cart-count bump", 2)  # pops right after an add
    assert cart_badge(client.get("/products").text) == ("cart-count", 2)  # no pop on reload


def test_add_to_cart_form_carries_product_data(client, session):
    seed(session, date.today())
    html = client.get("/search", params={"q": "tofu"}).text

    props = amp_props(html, 'data-amp-form="add-to-cart"')
    assert props["brand"] == "Sprout Kitchen"
    assert props["price"] == 2.99
    assert props["source"] == "search"


def test_recording_notice_and_env_appear_with_a_key(client, with_key):
    page = client.get("/").text
    assert "session recordings" in page
    assert 'data-app-env="local"' in page


def test_no_recording_notice_without_a_key(client):
    assert "session recordings" not in client.get("/").text
