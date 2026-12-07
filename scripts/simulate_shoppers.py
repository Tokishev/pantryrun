"""Simulated shoppers: real browser sessions against the running app.

Replays only exist for sessions a real browser recorded, so this drives headless Chromium with
Playwright instead of sending synthetic events. Each shopper gets a fresh browser context, so
device IDs, sessions and identity merges behave like separate people.

    make run                                        # in one terminal
    python -m scripts.simulate_shoppers --shoppers 60 --seed 7

All data is fake: @example.test emails, and the made-up address and public test card the
payment page comes pre-filled with.
Whether the star-rating survey appears is up to Amplitude's targeting, so shoppers carry
on when it doesn't. Run it once a day for a few days so retention charts span several days.
"""

import argparse
import random
import re
import sys
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from playwright.sync_api import Page, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeout

BASE_URL = "http://localhost:8000"  # replaced by --base-url
PASSWORD = "simulated-shopper-1"  # test value for simulated accounts only
FAILURE_DIR = Path("simulator-failures")  # screenshots of failed shoppers (git-ignored)
SURVEY_QUESTION = "How was your PantryRun experience"
SURVEY_WAIT_MS = 10_000  # the survey shows a couple of seconds after the confirmation page
# How simulated members rate an order (stars -> weight). 5 stars claims 10% off.
STAR_WEIGHTS = {5: 55, 4: 15, 3: 8, 2: 7, 1: 15}
ONE_STAR_FEEDBACK = [
    "Every same-day slot was full.",
    "The delivery fee was a surprise at checkout.",
    "It took a while to find an open delivery slot.",
]

ORGANIC = ["Organic Bananas", "Organic Baby Spinach", "Organic Carrots", "Organic Gala Apples"]
MEAT = ["Chicken Breast", "Atlantic Salmon Fillet", "Wild Shrimp", "Beef Sirloin Steak"]
ESSENTIALS = ["Long Grain Rice", "Spaghetti", "Canned Tomatoes", "Rolled Oats", "Chickpeas"]
BROWSE_CATEGORIES = ["Produce", "Bakery", "Pantry", "Plant Protein"]

# Persona name -> share of shoppers (from the plan).
PERSONAS = {
    "organic_regular": 0.20,
    "butcher_counter": 0.20,
    "slot_frustrated": 0.25,
    "browser_only": 0.20,
    "family_stock_up": 0.15,
}


@dataclass
class Shopper:
    number: int
    persona: str
    email: str
    rng: random.Random


# --- Small human-like steps ------------------------------------------------------------------


def pause(shopper: Shopper, low=0.4, high=1.2) -> None:
    time.sleep(shopper.rng.uniform(low, high))


def search(page: Page, shopper: Shopper, term: str) -> None:
    box = page.locator("header input[name=q]")
    box.fill(term)
    pause(shopper, 0.2, 0.6)
    box.press("Enter")
    page.wait_for_load_state()


def add_from_page(page: Page, shopper: Shopper, product_name: str) -> None:
    card = page.locator("li.product", has=page.get_by_role("heading", name=product_name))
    card.get_by_role("button", name="Add to cart").click()
    page.wait_for_load_state()
    pause(shopper)


def search_and_add(page: Page, shopper: Shopper, term: str, product_name: str) -> None:
    search(page, shopper, term)
    pause(shopper)
    add_from_page(page, shopper, product_name)


def browse_and_add(page: Page, shopper: Shopper, category: str) -> None:
    page.goto(f"{BASE_URL}/products?category={category}")
    pause(shopper)
    names = page.locator("li.product h3").all_inner_texts()
    add_from_page(page, shopper, shopper.rng.choice(names))


def set_quantities(page: Page, shopper: Shopper, quantity_range: tuple[int, int]) -> None:
    """On the cart page, raise every line's quantity (the family stock-up)."""
    page.goto(f"{BASE_URL}/cart")
    for index in range(page.locator("table.lines tbody tr").count()):
        row = page.locator("table.lines tbody tr").nth(index)
        row.locator("input[name=quantity]").fill(str(shopper.rng.randint(*quantity_range)))
        row.get_by_role("button", name="Update").click()
        page.wait_for_load_state()
        pause(shopper, 0.2, 0.6)


def join(page: Page, shopper: Shopper) -> None:
    """Follow a "Join PantryRun Perks" link on the page and create an account."""
    page.locator("main").get_by_role("link", name="Join PantryRun Perks").click()
    page.locator("input[name=email]").fill(shopper.email)
    page.locator("input[name=password]").fill(PASSWORD)
    pause(shopper)
    page.get_by_role("button", name="Create account").click()
    page.wait_for_load_state()


def start_checkout(page: Page, shopper: Shopper, join_now: bool = False, use_reward=False) -> None:
    """Cart -> checkout. Guests can check out as they are; a shopper who wants rewards joins
    from the link on the checkout page. A member with a reward picks it from the Discount
    code list (rewards never apply on their own)."""
    page.goto(f"{BASE_URL}/cart")
    pause(shopper)
    page.locator("main").get_by_role("link", name="Checkout").click()
    page.wait_for_load_state()
    if join_now:
        join(page, shopper)
    pause(shopper)
    codes = page.locator("select[name=discount_id]")
    if use_reward and codes.count():
        codes.select_option(index=1)  # index 0 is "No discount"
        pause(shopper)
        page.get_by_role("button", name="Apply").click()
        page.wait_for_load_state()
        pause(shopper)
    page.get_by_role("link", name="Choose a delivery slot").click()
    page.wait_for_load_state()


def tap_full_slots(page: Page, shopper: Shopper, taps: int) -> None:
    """Today's slots are always full; some shoppers tap them anyway."""
    full = page.locator(".day.today .slot-full")
    for _ in range(taps):
        # force=True: the buttons are aria-disabled, so Playwright would wait for them to be
        # enabled forever. A real shopper just taps.
        full.nth(shopper.rng.randrange(full.count())).click(force=True)
        pause(shopper, 0.3, 0.9)


def choose_open_slot(page: Page, shopper: Shopper) -> None:
    if shopper.rng.random() < 0.5:
        tap_full_slots(page, shopper, 1)  # many shoppers try same-day first
    page.mouse.wheel(0, 900)
    pause(shopper)
    page.locator('form[data-amp-form="choose-slot"] button').first.click()
    page.wait_for_load_state()


def pay(page: Page, shopper: Shopper) -> None:
    """The form comes pre-filled with a made-up address and a test card: check it, then pay."""
    pause(shopper)
    page.get_by_role("button", name=re.compile("Place order")).click()
    page.wait_for_url(re.compile(r"/orders/\d+"))


def rate_order(page: Page, shopper: Shopper) -> bool:
    """Answer the 1-5 star survey if Amplitude shows it. 1 star leaves feedback; 5 stars
    claims 10% off a later order. Returns True if a reward was claimed.

    The survey is built in the Amplitude UI, so these selectors use its visible text and the
    Guides and Surveys CSS classes. If its wording changes, update SURVEY_QUESTION and the
    button names here.
    """
    try:
        page.get_by_text(SURVEY_QUESTION).wait_for(timeout=SURVEY_WAIT_MS)
    except PlaywrightTimeout:
        return False  # not shown: a guest, the holdout, or not published yet
    stars = shopper.rng.choices(list(STAR_WEIGHTS), weights=list(STAR_WEIGHTS.values()))[0]
    pause(shopper)
    try:
        rating = page.locator(".amplitude-engagement-rating__stars")
        rating.locator("button, [role=radio], input, label").nth(stars - 1).click()
        pause(shopper, 0.3, 0.8)
        page.get_by_role("button", name="Submit").click()
        if stars == 1:
            box = page.locator(".amplitude-engagement-text-input, textarea").first
            box.fill(shopper.rng.choice(ONE_STAR_FEEDBACK), timeout=5_000)
            pause(shopper)
            page.get_by_role("button", name="Send").click()
            return False
        if stars == 5:
            page.get_by_role("button", name="Claim 10% off").click(timeout=5_000)
            page.get_by_text("Thanks for the 5 stars").wait_for(timeout=10_000)  # page reloads
            return True
        page.get_by_role("button", name="Done").click(timeout=5_000)
        return False
    except PlaywrightTimeout:
        return False


def flush_analytics(page: Page) -> None:
    """Give queued browser events and replay data a moment to upload before the context closes."""
    try:
        page.evaluate("window.amplitude ? window.amplitude.flush().promise : null")
    except Exception:
        pass
    time.sleep(2)


# --- Personas --------------------------------------------------------------------------------


def organic_regular(page: Page, shopper: Shopper) -> str:
    """Joins at checkout and rates the order; after 5 stars, comes back to use the 10%."""
    for name in shopper.rng.sample(ORGANIC, 3):
        search_and_add(page, shopper, "organic", name)
    start_checkout(page, shopper, join_now=True)
    choose_open_slot(page, shopper)
    pay(page, shopper)
    if not rate_order(page, shopper):
        return "joined at checkout, ordered, no reward (no survey or under 5 stars)"
    page.goto(f"{BASE_URL}/")
    pause(shopper, 1, 2)
    search_and_add(page, shopper, "organic", shopper.rng.choice(ORGANIC))
    start_checkout(page, shopper, use_reward=True)
    choose_open_slot(page, shopper)
    pay(page, shopper)
    rate_order(page, shopper)
    return "joined at checkout, 5 stars, came back and used the 10%"


def butcher_counter(page: Page, shopper: Shopper) -> str:
    """Orders as a guest, joins from the confirmation page (the order joins their profile),
    then orders again as a member and rates it."""
    for name in shopper.rng.sample(MEAT, 2):
        search_and_add(page, shopper, name.split()[-1].lower(), name)
    start_checkout(page, shopper)
    choose_open_slot(page, shopper)
    pay(page, shopper)
    pause(shopper, 1, 2)
    join(page, shopper)  # back on the same confirmation page, now as a member
    search_and_add(page, shopper, "salmon", "Atlantic Salmon Fillet")
    start_checkout(page, shopper)
    choose_open_slot(page, shopper)
    pay(page, shopper)
    claimed = rate_order(page, shopper)
    return "guest order, joined after it, ordered again" + (", 5 stars" if claimed else "")


def slot_frustrated(page: Page, shopper: Shopper) -> str:
    search_and_add(page, shopper, "sourdough", "Sourdough Loaf")
    browse_and_add(page, shopper, shopper.rng.choice(BROWSE_CATEGORIES))
    start_checkout(page, shopper)  # as a guest
    tap_full_slots(page, shopper, shopper.rng.randint(3, 6))
    page.mouse.wheel(0, 1200)  # scrolls through the later days and the fee
    pause(shopper, 1.5, 3)
    page.mouse.wheel(0, -1200)
    pause(shopper, 0.5, 1.5)
    return "left at the delivery slot step"


def family_stock_up(page: Page, shopper: Shopper) -> str:
    """A big basket. About half join at checkout; the rest order as guests and never join."""
    for name in shopper.rng.sample(ESSENTIALS, 4):
        search_and_add(page, shopper, name.split()[-1].lower(), name)
    set_quantities(page, shopper, (5, 7))  # 20+ units
    joins = shopper.rng.random() < 0.5
    start_checkout(page, shopper, join_now=joins)
    choose_open_slot(page, shopper)
    pay(page, shopper)
    if not joins:
        return "big order as a guest"
    claimed = rate_order(page, shopper)
    return "joined, big order" + (", 5 stars" if claimed else "")


def browser_only(page: Page, shopper: Shopper) -> str:
    """Browser-only shoppers search, look around and add to cart; they never check out."""
    term, name = shopper.rng.choice(
        [("apples", "Organic Gala Apples"), ("coffee", "Ground Coffee"), ("tofu", "Firm Tofu")]
    )
    search_and_add(page, shopper, term, name)
    browse_and_add(page, shopper, shopper.rng.choice(BROWSE_CATEGORIES))
    page.goto(f"{BASE_URL}/cart")
    pause(shopper, 1, 2)
    return "browsed and added to cart, never checked out"


RUN = {
    "organic_regular": organic_regular,
    "butcher_counter": butcher_counter,
    "slot_frustrated": slot_frustrated,
    "browser_only": browser_only,
    "family_stock_up": family_stock_up,
}


# --- Running ---------------------------------------------------------------------------------


def persona_list(count: int, rng: random.Random) -> list[str]:
    """Exactly the planned mix (rounded), in a seeded random order."""
    names = []
    for name, share in PERSONAS.items():
        names += [name] * round(count * share)
    while len(names) < count:
        names.append("browser_only")
    names = names[:count]
    rng.shuffle(names)
    return names


def check_app_is_running() -> None:
    try:
        urllib.request.urlopen(f"{BASE_URL}/health", timeout=5)
    except OSError:
        sys.exit(f"PantryRun isn't running at {BASE_URL}. Start it with `make run` first.")


def main() -> None:
    global BASE_URL
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--shoppers", type=int, default=60)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--persona", choices=list(PERSONAS), help="run only this persona")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--headed", action="store_true", help="show the browser")
    args = parser.parse_args()
    BASE_URL = args.base_url.rstrip("/")
    check_app_is_running()

    rng = random.Random(args.seed)
    personas = [args.persona] * args.shoppers if args.persona else persona_list(args.shoppers, rng)
    run_stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    failures = 0

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=not args.headed)
        for number, persona in enumerate(personas, start=1):
            shopper = Shopper(
                number=number,
                persona=persona,
                email=f"shopper-{run_stamp}-{number}@example.test",
                rng=random.Random(rng.random()),
            )
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()
            try:
                page.goto(f"{BASE_URL}/")
                pause(shopper)
                outcome = RUN[persona](page, shopper)
                print(f"{number:3} {persona:16} {outcome}")
            except Exception as error:
                failures += 1
                first_line = str(error).splitlines()[0] if str(error) else type(error).__name__
                shot = FAILURE_DIR / f"{run_stamp}-{number}-{persona}.png"
                FAILURE_DIR.mkdir(exist_ok=True)
                page.screenshot(path=shot, full_page=True)
                print(f"{number:3} {persona:16} FAILED at {page.url}: {first_line} ({shot})")
            finally:
                flush_analytics(page)
                context.close()
        browser.close()

    print(f"\n{len(personas) - failures} of {len(personas)} shoppers finished without errors.")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
