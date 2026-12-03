"""POST /api/rewards/claim: called by analytics.js when a shopper presses the survey's
"Run callback" button (claim_reward). Returns the reward as JSON for the toast."""

from fastapi import APIRouter, HTTPException, Request

from app.analytics.context import Amp
from app.auth import current_customer
from app.db import DbSession
from app.models import utcnow
from app.services.discounts import describe, issue_discount

router = APIRouter()


@router.post("/api/rewards/claim")
def claim_reward(request: Request, db: DbSession, amp: Amp):
    customer = current_customer(request, db)
    if customer is None:
        raise HTTPException(status_code=401, detail="Log in to claim your reward.")
    discount = issue_discount(db, customer, amp, utcnow())
    return {
        "code": discount.code,
        "category": discount.category,
        "percent_off": discount.percent_off,
        "description": describe(discount),
        "used": discount.redeemed_at is not None,
    }
