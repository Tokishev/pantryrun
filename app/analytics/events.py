"""One builder function per server-side event. Each returns an outbox row that is not yet
saved; outbox.enqueue() saves it in the caller's transaction.

Rules every builder follows:
- user_id is the loyalty ID (pr_...), never the email or a database row number. A guest's
  order has no user ID: its device ID ties it to the browser, and Amplitude merges it into the
  profile when that browser joins or logs in.
- device_id and session_id come from the browser (AmpIds), so events join its profile and session.
- insert_id is stable for the business fact, so retries can never double count.
- No email, name, address, phone or card data in any property.
"""

import uuid

from app.analytics.context import AmpIds
from app.models import AnalyticsOutbox, Customer, Discount, Order

IDENTIFY = "$identify"


def _row(event_type: str, insert_id: str, customer: Customer | None, amp: AmpIds, **fields):
    return AnalyticsOutbox(
        event_type=event_type,
        insert_id=insert_id,
        user_id=customer.loyalty_id if customer else None,
        device_id=amp.device_id,
        session_id=amp.session_id,
        **fields,
    )


def loyalty_account_created(customer: Customer, amp: AmpIds, signup_source: str):
    """Sent once per customer. Carries the browser's device ID, so it performs the merge."""
    return _row(
        "Loyalty Account Created",
        f"loyalty-account-created-{customer.id}",
        customer,
        amp,
        event_properties={"signup_source": signup_source},
    )


def member_profile(customer: Customer, amp: AmpIds):
    """Identify: the user properties a member gets at sign-up."""
    return _row(
        IDENTIFY,
        f"identify-signup-{customer.id}",
        customer,
        amp,
        user_properties={
            "set": {"loyalty_member": True, "holdout_group": customer.holdout_group},
            "set_once": {"signup_date": customer.created_at.date().isoformat()},
        },
    )


def signed_in(customer: Customer, amp: AmpIds):
    """Links this device to an existing profile. Every login is a new fact, so a new insert_id."""
    return _row(
        "Signed In",
        f"signed-in-{uuid.uuid4()}",
        customer,
        amp,
        event_properties={"method": "password"},
    )


def segments_updated(customer: Customer, amp: AmpIds, segments, added, removed):
    """Audit trail: when a customer enters or leaves a segment."""
    return _row(
        "Segments Updated",
        f"segments-updated-{uuid.uuid4()}",
        customer,
        amp,
        event_properties={
            "segments": sorted(segments),
            "segments_added": sorted(added),
            "segments_removed": sorted(removed),
        },
    )


def segment_profile(customer: Customer, amp: AmpIds, segments, top_affinity: str, orders_30d: int):
    """Identify: segment user properties, used for chart breakdowns and survey targeting."""
    return _row(
        IDENTIFY,
        f"identify-segments-{uuid.uuid4()}",
        customer,
        amp,
        user_properties={
            "set": {
                "segments": sorted(segments),
                "top_affinity": top_affinity,
                "orders_30d": orders_30d,
            }
        },
    )


def discount_issued(discount: Discount, customer: Customer, amp: AmpIds):
    """Reward measurement: an order earned a reward. source "basket": every member order,
    matched to its basket (category). source "survey": the member rated it 5 stars and
    claimed 10% off."""
    return _row(
        "Discount Issued",
        f"discount-issued-{discount.id}",
        customer,
        amp,
        event_properties={
            "discount_id": discount.id,
            "order_id": discount.order_id,
            "category": discount.category,
            "percent_off": discount.percent_off,
            "source": discount.source,
        },
    )


def discount_redeemed(discount: Discount, order: Order, customer: Customer, amp: AmpIds):
    """Reward measurement: did the reward bring them back? Sent with Order Completed."""
    return _row(
        "Discount Redeemed",
        f"discount-redeemed-{discount.id}",  # a reward can only be redeemed once
        customer,
        amp,
        event_properties={
            "discount_id": discount.id,
            "order_id": order.id,
            "amount_off": order.discount_cents / 100,
        },
    )


def order_completed(order: Order, customer: Customer | None, amp: AmpIds, is_first_order: bool):
    """Funnel end and the source of truth for revenue. Members and guests alike."""
    total = order.total_cents / 100
    if customer is None and amp.device_id is None:
        # Amplitude needs a user or device ID. A guest whose browser sent none (no JavaScript,
        # or an ad blocker) still counts, as a device of its own.
        amp = AmpIds(device_id=f"guest-order-{order.id}", session_id=amp.session_id)
    return _row(
        "Order Completed",
        f"order-completed-{order.id}",
        customer,
        amp,
        revenue=total,
        event_properties={
            "order_id": order.id,
            "revenue": total,
            "item_count": sum(item.quantity for item in order.items),
            "delivery_fee": order.delivery_fee_cents / 100,
            "discount_id": order.discount_id,
            "discount_amount": order.discount_cents / 100,
            "is_first_order": is_first_order,
            "is_member": customer is not None,
        },
    )
