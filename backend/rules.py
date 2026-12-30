from __future__ import annotations

from datetime import date
from typing import Any, Optional

from pydantic import BaseModel

ADDENDUM_EFFECTIVE_DATE = date(2026, 11, 1)
HIGH_VALUE_THRESHOLD_CENTS = 50000
DEFAULT_AS_OF_DATE = date(2026, 12, 30)


class EligibilityResult(BaseModel):
    order_id: str
    eligible: bool
    reason_code: str
    explanation: str
    order_amount_cents: int
    restocking_fee_pct: int
    restocking_fee_cents: int
    refund_amount_cents: int
    days_since_delivery: int
    cancel_shipment_needed: bool
    requires_escalation: bool
    applied_rules: list[str]


def _parse_iso_date(value: str) -> date:
    return date.fromisoformat(value[:10])


def format_usd(cents: int) -> str:
    return f"${cents / 100:.2f}"


def compute_restocking_fee_cents(amount_cents: int, fee_pct: int) -> int:
    """Half-up integer rounding strictly in cents — zero floating point math."""
    return (amount_cents * fee_pct + 50) // 100


def evaluate_eligibility(
    order: dict[str, Any],
    account: dict[str, Any],
    shipment: Optional[dict[str, Any]],
    existing_refunds: list[dict[str, Any]],
    reason: str = "customer_request",
    as_of_date: Optional[date] = None,
) -> EligibilityResult:
    """Pure deterministic policy & refund math engine."""
    today = as_of_date or DEFAULT_AS_OF_DATE
    order_id = str(order["id"])
    amount_cents = int(order["amount_cents"])
    category = str(order["category"]).lower()
    status = str(order["status"]).lower()
    is_defective = bool(order.get("is_defective"))
    tier = str(account["tier"]).lower()
    region = str(account["region"]).upper()
    ordered_at = _parse_iso_date(str(order["ordered_at"]))

    cancel_shipment_needed = (
        shipment is not None
        and str(shipment.get("status", "")).lower()
        in ("pending", "processing", "in_transit")
    )

    if order.get("delivered_at"):
        delivered_at = _parse_iso_date(str(order["delivered_at"]))
        days_since_delivery = max(0, (today - delivered_at).days)
    else:
        days_since_delivery = 0

    def _ineligible(
        code: str,
        explanation: str,
        rules: list[str],
        requires_escalation: bool = False,
    ) -> EligibilityResult:
        return EligibilityResult(
            order_id=order_id,
            eligible=False,
            reason_code=code,
            explanation=explanation,
            order_amount_cents=amount_cents,
            restocking_fee_pct=0,
            restocking_fee_cents=0,
            refund_amount_cents=0,
            days_since_delivery=days_since_delivery,
            cancel_shipment_needed=False,
            requires_escalation=requires_escalation,
            applied_rules=rules,
        )

    def _eligible(
        code: str,
        explanation: str,
        fee_pct: int,
        rules: list[str],
    ) -> EligibilityResult:
        fee_cents = compute_restocking_fee_cents(amount_cents, fee_pct)
        refund_cents = amount_cents - fee_cents
        return EligibilityResult(
            order_id=order_id,
            eligible=True,
            reason_code=code,
            explanation=explanation,
            order_amount_cents=amount_cents,
            restocking_fee_pct=fee_pct,
            restocking_fee_cents=fee_cents,
            refund_amount_cents=refund_cents,
            days_since_delivery=days_since_delivery,
            cancel_shipment_needed=cancel_shipment_needed,
            requires_escalation=False,
            applied_rules=rules,
        )

    # 1. Double-refund protection
    completed_refunds = [
        r for r in existing_refunds if str(r.get("status", "")).lower() == "completed"
    ]
    if completed_refunds or status == "refunded":
        return _ineligible(
            "ALREADY_REFUNDED",
            f"Order {order_id} already has a completed refund and cannot be refunded again.",
            ["Chargeback and Disputes §1.2"],
        )

    # 2. Active dispute / chargeback
    if status == "disputed":
        return _ineligible(
            "ORDER_DISPUTED",
            f"Order {order_id} has an active dispute/chargeback and must be escalated to the Disputes team.",
            ["Chargeback and Disputes §1.1"],
            requires_escalation=True,
        )

    # 3. Prior partial failure already escalated
    if status == "refund_failed_escalated":
        return _ineligible(
            "ALREADY_ESCALATED",
            f"Order {order_id} previously experienced a partial failure (shipment cancelled / refund timed out) and is already escalated to Operations.",
            ["Shipping and SLA §2.2"],
            requires_escalation=True,
        )

    # 4. High-value fraud review threshold (> $500.00)
    if amount_cents > HIGH_VALUE_THRESHOLD_CENTS:
        return _ineligible(
            "HIGH_VALUE_ESCALATION",
            f"Order {order_id} ({format_usd(amount_cents)}) exceeds the $500.00 automatic refund threshold and requires manual Fraud/Ops review.",
            ["Fraud and Escalation §1.1"],
            requires_escalation=True,
        )

    # 5. Defective item override (Warranty Policy §1.1 — overrides Addendum, tier, and Final Sale)
    if is_defective:
        if days_since_delivery <= 60:
            return _eligible(
                "ELIGIBLE_DEFECTIVE_WARRANTY",
                (
                    f"Order {order_id} is marked defective and is within the 60-day warranty window "
                    f"({days_since_delivery} days since delivery). Full 100% refund ({format_usd(amount_cents)}) "
                    f"with 0% restocking fee overrides standard/electronics/final-sale rules."
                ),
                0,
                ["Warranty Policy §1.1"],
            )
        return _ineligible(
            "WARRANTY_WINDOW_EXPIRED",
            (
                f"Order {order_id} is marked defective but is past the 60-day warranty window "
                f"({days_since_delivery} days since delivery). Escalate to manufacturer warranty team."
            ),
            ["Warranty Policy §1.2"],
            requires_escalation=True,
        )

    # 6. Final sale & hazmat exclusion (only defective override above bypasses this)
    if category in ("final_sale", "hazmat"):
        return _ineligible(
            "FINAL_SALE_NON_REFUNDABLE",
            f"Order {order_id} is in the non-refundable '{category}' category and is not defective.",
            ["Final Sale and Hazmat §1.1"],
        )

    pre_delivery_note = (
        " Pre-delivery shipment must be cancelled first." if cancel_shipment_needed else ""
    )

    # 7. Enterprise tier override (45-day window, 0% fee — overrides Addendum 2026-11-01)
    if tier == "enterprise":
        if days_since_delivery <= 45:
            rules = ["Account Tier Rules §2.3"]
            if category == "electronics" and ordered_at >= ADDENDUM_EFFECTIVE_DATE:
                rules.append("Addendum 2026-11-01 §1.2")
            return _eligible(
                "ELIGIBLE_ENTERPRISE",
                (
                    f"Enterprise-tier order {order_id} is {days_since_delivery} days since delivery "
                    f"(within 45-day window). All restocking fees waived (0% fee); refund {format_usd(amount_cents)}."
                    f"{pre_delivery_note}"
                ),
                0,
                rules,
            )
        return _ineligible(
            "RETURN_WINDOW_EXPIRED",
            f"Enterprise-tier order {order_id} is {days_since_delivery} days since delivery, exceeding the 45-day return window.",
            ["Account Tier Rules §2.3"],
        )

    # 8. Pro tier (21 days 0%, 22–35 days 10%)
    if tier == "pro":
        if days_since_delivery <= 21:
            return _eligible(
                "ELIGIBLE_PRO_FULL",
                (
                    f"Pro-tier order {order_id} is {days_since_delivery} days since delivery "
                    f"(within 21-day 0%-fee window). Refund {format_usd(amount_cents)}.{pre_delivery_note}"
                ),
                0,
                ["Account Tier Rules §2.2"],
            )
        if days_since_delivery <= 35:
            fee_cents = compute_restocking_fee_cents(amount_cents, 10)
            return _eligible(
                "ELIGIBLE_PRO_LATE",
                (
                    f"Pro-tier order {order_id} is {days_since_delivery} days since delivery "
                    f"(days 22–35 window). A 10% restocking fee ({format_usd(fee_cents)}) applies; "
                    f"refund {format_usd(amount_cents - fee_cents)}.{pre_delivery_note}"
                ),
                10,
                ["Account Tier Rules §2.2", "Return Condition and Restocking §1.2"],
            )
        return _ineligible(
            "RETURN_WINDOW_EXPIRED",
            f"Pro-tier order {order_id} is {days_since_delivery} days since delivery, exceeding the 35-day return window.",
            ["Account Tier Rules §2.2"],
        )

    # 9. Standard tier: check Dated Addendum 2026-11-01 for electronics ordered >= 2026-11-01
    if category == "electronics" and ordered_at >= ADDENDUM_EFFECTIVE_DATE:
        if days_since_delivery <= 7:
            return _eligible(
                "ELIGIBLE_ELECTRONICS_EARLY",
                (
                    f"Standard-tier electronics order {order_id} (ordered {ordered_at.isoformat()}) is "
                    f"{days_since_delivery} days since delivery (within 7-day 0%-fee window). "
                    f"Refund {format_usd(amount_cents)}.{pre_delivery_note}"
                ),
                0,
                ["Addendum 2026-11-01 §1.1"],
            )
        if days_since_delivery <= 30:
            fee_cents = compute_restocking_fee_cents(amount_cents, 20)
            return _eligible(
                "ELIGIBLE_ELECTRONICS_ADDENDUM_FEE",
                (
                    f"Standard-tier electronics order {order_id} (ordered {ordered_at.isoformat()}) is "
                    f"{days_since_delivery} days since delivery (days 8–30 under Addendum 2026-11-01). "
                    f"A 20% restocking fee ({format_usd(fee_cents)}) applies; "
                    f"refund {format_usd(amount_cents - fee_cents)}.{pre_delivery_note}"
                ),
                20,
                ["Addendum 2026-11-01 §1.1", "Return Condition and Restocking §1.2"],
            )
        return _ineligible(
            "RETURN_WINDOW_EXPIRED",
            f"Standard-tier electronics order {order_id} is {days_since_delivery} days since delivery, exceeding the 30-day window.",
            ["Addendum 2026-11-01 §1.1"],
        )

    # 10. Standard tier: EU/UK regional exception (days 15–30 -> 10% instead of 15%)
    if region in ("EU", "UK"):
        if days_since_delivery <= 14:
            return _eligible(
                "ELIGIBLE_STANDARD_FULL",
                (
                    f"Standard-tier {region} order {order_id} is {days_since_delivery} days since delivery "
                    f"(within 14-day 0%-fee window). Refund {format_usd(amount_cents)}.{pre_delivery_note}"
                ),
                0,
                ["Regional Exceptions §1.1", "Refund Policy §2.1"],
            )
        if days_since_delivery <= 30:
            fee_cents = compute_restocking_fee_cents(amount_cents, 10)
            return _eligible(
                "ELIGIBLE_REGIONAL_EU_UK_LATE",
                (
                    f"Standard-tier {region} order {order_id} is {days_since_delivery} days since delivery "
                    f"(days 15–30 window). Regional 10% restocking fee ({format_usd(fee_cents)}) overrides "
                    f"baseline 15% fee; refund {format_usd(amount_cents - fee_cents)}.{pre_delivery_note}"
                ),
                10,
                ["Regional Exceptions §1.1", "Return Condition and Restocking §1.2"],
            )
        return _ineligible(
            "RETURN_WINDOW_EXPIRED",
            f"Standard-tier {region} order {order_id} is {days_since_delivery} days since delivery, exceeding the 30-day return window.",
            ["Regional Exceptions §1.1"],
        )

    # 11. Standard baseline policy
    if days_since_delivery <= 14:
        return _eligible(
            "ELIGIBLE_STANDARD_FULL",
            (
                f"Standard-tier order {order_id} is {days_since_delivery} days since delivery "
                f"(within 14-day 0%-fee window). Refund {format_usd(amount_cents)}.{pre_delivery_note}"
            ),
            0,
            ["Refund Policy §2.1"],
        )
    if days_since_delivery <= 30:
        fee_cents = compute_restocking_fee_cents(amount_cents, 15)
        return _eligible(
            "ELIGIBLE_STANDARD_LATE",
            (
                f"Standard-tier order {order_id} is {days_since_delivery} days since delivery "
                f"(days 15–30 window). A 15% restocking fee ({format_usd(fee_cents)}) applies; "
                f"refund {format_usd(amount_cents - fee_cents)}.{pre_delivery_note}"
            ),
            15,
            ["Refund Policy §2.2", "Return Condition and Restocking §1.2"],
        )
    return _ineligible(
        "RETURN_WINDOW_EXPIRED",
        f"Standard-tier order {order_id} is {days_since_delivery} days since delivery, exceeding the 30-day return window.",
        ["Refund Policy §2.3"],
    )
