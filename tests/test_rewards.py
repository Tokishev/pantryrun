"""Rewards: a member who rates an order 5 stars in the survey claims 10% off a later order.
Claiming is idempotent per order, guests never earn one, a reward applies only when chosen at
checkout, redeeming marks it used, and each step writes its analytics events."""

import re
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.analytics.context import AmpIds
from app.auth import create_customer
from app.models import (
    AnalyticsOutbox,
    CartItem,
    Customer,
    DeliverySlot,
    Discount,
    Order,
    Product,
    utcnow,
)
from app.services import segments
from app.services.discounts import discount_cents, issue_discount
from app.services.orders import place_order
from scripts.seed import seed
from tests.helpers import csrf_from, sign_up

AMP = AmpIds(device_id="browser-device-123", session_id=1_796_000_000_000)


@pytest.fixture
def member(session):
    seed(session, date.today())
    customer = create_customer(session, "rewards@example.test", "correct-horse-9")
    session.commit()
    return customer


def product(session, name):
    return session.scalar(select(Product).where(Product.name == name))


def fill_cart(session, cart_id, *names_and_quantities):
    for name, quantity in names_and_quantities:
        session.add(
            CartItem(cart_id=cart_id, product_id=product(session, name).id, quantity=quantity)
        )
    session.commit()


def buy(session, customer, cart_id, token, discount=None):
    tomorrow = date.today() + timedelta(days=1)
    slot = session.scalar(select(DeliverySlot).where(DeliverySlot.slot_date == tomorrow))
    order = place_order(
        session,
        customer=customer,
        cart_id=cart_id,
        slot_id=slot.id,
        checkout_token=token,
        delivery_address="1 Example Street",
        today=date.today(),
        amp=AMP,
        discount_id=discount.id if discount else None,
    )
    return order


_counter = iter(range(1, 10_000))


def earn(session, customer, *names_and_quantities):
    """Place an order with these items and accept its reward."""
    n = next(_counter)
    fill_cart(session, f"cart-earn-{n}", *names_and_quantities)
    order = buy(session, customer, f"cart-earn-{n}", f"token-earn-{n}")
    return issue_discount(session, customer, order, AMP, utcnow())


def outbox_types(session):
    return [row.event_type for row in session.scalars(select(AnalyticsOutbox))]


# --- Issuing ---------------------------------------------------------------------------------


def test_claiming_twice_returns_the_same_discount_and_one_event(session, member):
    fill_cart(session, "cart-1", ("Bagels", 1))
    order = buy(session, member, "cart-1", "token-1")

    first = issue_discount(session, member, order, AMP, utcnow())
    second = issue_discount(session, member, order, AMP, utcnow())

    assert first.id == second.id
    assert first.order_id == order.id
    assert outbox_types(session).count("Discount Issued") == 1
    issued = session.scalars(select(AnalyticsOutbox)).all()[-1]
    assert issued.insert_id == f"discount-issued-{first.id}"
    assert issued.event_properties == {
        "discount_id": first.id,
        "order_id": order.id,
        "percent_off": 10,
        "source": "survey",
    }


def test_every_order_earns_its_own_discount(session, member):
    first = earn(session, member, ("Bagels", 1))
    second = earn(session, member, ("Bagels", 1))
    third = earn(session, member, ("Bagels", 1))
    assert len({first.id, second.id, third.id}) == 3


def test_every_reward_is_10_percent_off_the_order_whatever_was_bought(session, member):
    for basket in (("Organic Bananas", 4), ("Chicken Breast", 2), ("Bagels", 1)):
        reward = earn(session, member, basket)
        assert (reward.category, reward.percent_off) == (segments.GENERAL, 10)


# --- What each reward is worth ---------------------------------------------------------------


def priced(session, category, delivery_fee, *names_and_quantities):
    fill_cart(session, "cart-price", *names_and_quantities)
    lines = session.scalars(select(CartItem).where(CartItem.cart_id == "cart-price")).all()
    return discount_cents(Discount(category=category), lines, delivery_fee)


def test_organic_reward_is_10_percent_of_organic_produce_only(session, member):
    # 2 x $4.99 organic apples = $9.98 -> 99 cents. The organic peanut butter isn't produce.
    amount = priced(
        session,
        segments.ORGANIC_BUYER,
        799,
        ("Organic Gala Apples", 2),
        ("Organic Peanut Butter", 1),
    )
    assert amount == 99


def test_store_brand_reward_makes_the_cheapest_essentials_item_free(session, member):
    amount = priced(
        session, segments.STORE_BRAND_BUYER, 799, ("Long Grain Rice", 1), ("Chickpeas", 2)
    )
    assert amount == 129  # one can of chickpeas


def test_family_reward_is_free_delivery(session, member):
    assert priced(session, segments.FAMILY_STOCKER, 799, ("Bagels", 1)) == 799


def test_reward_that_does_not_apply_is_worth_nothing(session, member):
    assert priced(session, segments.MEAT_SEAFOOD_LOVER, 799, ("Bagels", 1)) == 0


# --- Redeeming -------------------------------------------------------------------------------


def test_a_discount_is_not_used_unless_chosen(session, member):
    discount = earn(session, member, ("Bagels", 1))
    fill_cart(session, "cart-x", ("Sourdough Loaf", 2))

    order = buy(session, member, "cart-x", "token-x")  # no code chosen at checkout

    session.refresh(discount)
    assert order.discount_id is None
    assert discount.redeemed_at is None


def test_a_chosen_discount_is_redeemed_and_recorded(session, member):
    discount = earn(session, member, ("Bagels", 1))  # general: 10% off
    fill_cart(session, "cart-b", ("Sourdough Loaf", 2))  # $10.98

    order = buy(session, member, "cart-b", "token-b", discount)

    session.refresh(discount)
    assert discount.redeemed_at is not None
    assert order.discount_id == discount.id
    assert order.discount_cents == 109
    assert order.total_cents == 1098 + 799 - 109
    assert outbox_types(session)[-2:] == ["Order Completed", "Discount Redeemed"]
    redeemed = session.scalars(select(AnalyticsOutbox)).all()[-1]
    assert redeemed.event_properties == {
        "discount_id": discount.id,
        "order_id": order.id,
        "amount_off": 1.09,
    }


def test_a_used_discount_is_not_applied_again(session, member):
    discount = earn(session, member, ("Bagels", 1))
    fill_cart(session, "cart-c", ("Bagels", 1))
    buy(session, member, "cart-c", "token-c", discount)
    fill_cart(session, "cart-d", ("Bagels", 1))

    second = buy(session, member, "cart-d", "token-d", discount)

    assert second.discount_id is None
    assert second.discount_cents == 0


def test_older_reward_that_does_not_apply_stays_unused(session, member):
    # A butcher-counter reward from before 6 December 2026, when rewards followed the basket.
    discount = Discount(
        code="PR-OLDMEAT1",
        customer_id=member.id,
        category=segments.MEAT_SEAFOOD_LOVER,
        percent_off=10,
        source="order",
        issued_at=utcnow(),
    )
    session.add(discount)
    session.commit()
    fill_cart(session, "cart-g", ("Bagels", 1))

    order = buy(session, member, "cart-g", "token-g", discount)

    session.refresh(discount)
    assert order.discount_id is None
    assert discount.redeemed_at is None


def test_another_members_discount_is_refused(session, member):
    someone_else = create_customer(session, "other@example.test", "correct-horse-9")
    session.commit()
    theirs = earn(session, someone_else, ("Bagels", 1))
    fill_cart(session, "cart-h", ("Bagels", 1))

    order = buy(session, member, "cart-h", "token-h", theirs)

    assert order.discount_id is None


# --- On the website: the confirmation page's offer, guests, and the checkout drop-down --------


def order_on_site(client, session, product="Bagels"):
    """Add a product, choose tomorrow's first slot and pay, like a shopper. Returns the
    confirmation page's URL."""
    page = client.get("/products").text
    product_id = session.scalar(select(Product.id).where(Product.name == product))
    client.post("/cart/add", data={"product_id": product_id, "csrf_token": csrf_from(page)})
    tomorrow = date.today() + timedelta(days=1)
    slot = session.scalar(select(DeliverySlot).where(DeliverySlot.slot_date == tomorrow))
    page = client.get("/checkout/delivery").text
    client.post("/checkout/delivery", data={"slot_id": slot.id, "csrf_token": csrf_from(page)})
    page = client.get("/checkout/payment").text
    response = client.post(
        "/checkout/place",
        data={
            "csrf_token": csrf_from(page),
            "checkout_token": page.split('name="checkout_token" value="')[1].split('"')[0],
            "delivery_address": "1 Example Street",
            "card_number": "4242 4242 4242 4242",
            "card_expiry": "12/30",
            "card_cvc": "123",
            "amp_device_id": "browser-device-123",
            "amp_session_id": "1796000000000",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text
    return response.headers["location"]


def claim(client, url):
    """What the survey's claim_reward callback does: POST with the CSRF and ID headers."""
    page = client.get(url).text
    token = re.search(r'data-csrf-token="([^"]+)"', page).group(1)
    headers = {"X-CSRF-Token": token, "X-Amp-Device-Id": "browser-device-123"}
    return client.post(url + "/reward", headers=headers, follow_redirects=False)


def test_confirmation_page_has_no_pop_up_and_tells_the_survey_who_to_ask(client, session):
    seed(session, date.today())
    sign_up(client, "rated@example.test")
    page = client.get(order_on_site(client, session)).text.replace("&#34;", '"')

    assert "reward-offer" not in page and "data-amp-form" not in page.split("<main")[1]
    # The survey's audience: Order Confirmation Viewed's properties.
    assert '"loyalty_member": true' in page and '"holdout_group": false' in page


def test_five_stars_claims_10_percent_once_per_order(client, session):
    seed(session, date.today())
    sign_up(client, "five@example.test")

    for _ in range(2):  # every order can be rated, so each can earn one
        url = order_on_site(client, session)
        response = claim(client, url)
        assert response.status_code == 200
        assert response.json()["description"] == "10% off your order"
        assert claim(client, url).json() == response.json()  # a double click: same code
        page = client.get(url).text
        assert "Thanks for the 5 stars" in page and response.json()["code"] in page

    assert session.scalar(select(func.count()).select_from(Discount)) == 2
    assert outbox_types(session).count("Discount Issued") == 2
    issued = session.scalars(
        select(AnalyticsOutbox).where(AnalyticsOutbox.event_type == "Discount Issued")
    ).first()
    assert issued.device_id == "browser-device-123"  # joins the browser's session


def test_claiming_needs_the_csrf_header(client, session):
    seed(session, date.today())
    sign_up(client, "nocsrf@example.test")
    url = order_on_site(client, session)
    assert client.post(url + "/reward").status_code == 403
    assert session.scalar(select(func.count()).select_from(Discount)) == 0


def test_guests_can_order_but_earn_no_reward(client, session):
    seed(session, date.today())

    url = order_on_site(client, session)
    page = client.get(url).text

    assert "Ordered as a guest" in page
    order = session.scalar(select(Order))
    assert order.customer_id is None and order.is_guest
    completed = session.scalar(
        select(AnalyticsOutbox).where(AnalyticsOutbox.event_type == "Order Completed")
    )
    assert completed.user_id is None  # no profile yet: the browser's device carries it
    assert completed.device_id == "browser-device-123"
    assert completed.event_properties["is_member"] is False
    # Claiming a reward for a guest order isn't possible: it asks them to log in.
    response = claim(client, url)
    assert response.status_code == 303 and "/login" in response.headers["location"]


def test_joining_attaches_the_guest_orders_without_a_reward(client, session):
    seed(session, date.today())
    url = order_on_site(client, session, product="Organic Bananas")

    token = csrf_from(client.get(f"/signup?next={url}").text)
    client.post(
        "/signup",
        data={
            "email": "joined@example.test",
            "password": "correct-horse-9",
            "next": url,
            "csrf_token": token,
        },
    )

    order = session.scalar(select(Order))
    session.refresh(order)
    customer = session.scalar(select(Customer).where(Customer.email == "joined@example.test"))
    assert order.customer_id == customer.id
    page = client.get(url).text  # still theirs to see, now as a member
    assert "It's in your account now" in page
    assert claim(client, url).status_code == 403  # a guest order never earns a reward
    created = session.scalar(
        select(AnalyticsOutbox).where(AnalyticsOutbox.event_type == "Loyalty Account Created")
    )
    assert created.event_properties == {"signup_source": "order_confirmation"}
    # The attached order counts for segments right away.
    assert "$identify" in outbox_types(session)
    # The next order, as a member, can.
    assert claim(client, order_on_site(client, session)).status_code == 200


def test_other_peoples_orders_stay_private(client, session):
    seed(session, date.today())
    url = order_on_site(client, session)  # a guest's order
    client.cookies.clear()
    assert client.get(url).status_code == 404


def test_checkout_offers_the_members_codes_and_applies_the_chosen_one(client, session):
    seed(session, date.today())
    sign_up(client, "picker@example.test")
    claim(client, order_on_site(client, session))
    discount = session.scalar(select(Discount))
    page = client.get("/products").text
    product_id = page.split('name="product_id" value="')[1].split('"')[0]
    client.post("/cart/add", data={"product_id": product_id, "csrf_token": csrf_from(page)})

    review = client.get("/checkout").text
    assert discount.code in review  # in the drop-down
    assert "Discount applied" not in review  # nothing applies on its own

    chosen = client.post(
        "/checkout/discount", data={"discount_id": discount.id, "csrf_token": csrf_from(review)}
    ).text
    assert "Discount applied: 10% off your order" in chosen
