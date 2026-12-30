from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel

_CITATION_RE = re.compile(r"\[([^\[\]]+?)\s+(§\d+(?:\.\d+)?)\]")
_CURRENCY_RE = re.compile(r"\$([0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,2})?)")
_PERCENT_RE = re.compile(r"\b([0-9]{1,3})%")

# Safety citations explicitly defined in SYSTEM_INSTRUCTION so abstention/refusal replies pass.
_BUILTIN_ALLOWED_CITATIONS: set[tuple[str, str]] = {
    ("fraud and escalation", "§1.2"),
    ("fraud and escalation", "§1.3"),
}

_CENT_FIELDS = (
    "amount_cents",
    "order_amount_cents",
    "refund_amount_cents",
    "restocking_fee_cents",
    "existing_refunded_cents",
)


class GroundingResult(BaseModel):
    passed: bool
    checked_citations: list[str]
    checked_numbers: list[str]
    violations: list[str]


def _usd_str_to_cents(raw: str) -> int:
    clean = raw.replace(",", "")
    if "." in clean:
        dollars_s, frac_s = clean.split(".", 1)
        frac_s = (frac_s + "00")[:2]
        return int(dollars_s) * 100 + int(frac_s)
    return int(clean) * 100


def _collect_evidence(
    retrieved_chunks: list[dict[str, Any]],
    tool_outputs: list[dict[str, Any]],
) -> tuple[set[tuple[str, str]], set[int], set[int]]:
    allowed_citations: set[tuple[str, str]] = set(_BUILTIN_ALLOWED_CITATIONS)
    allowed_cents: set[int] = set()
    allowed_percents: set[int] = set()

    for chunk in retrieved_chunks or []:
        title = str(chunk.get("title", "")).strip().lower()
        section = str(chunk.get("section", "")).strip()
        if title and section:
            allowed_citations.add((title, section))
        text = str(chunk.get("text", ""))
        for m in _CURRENCY_RE.finditer(text):
            allowed_cents.add(_usd_str_to_cents(m.group(1)))
        for m in _PERCENT_RE.finditer(text):
            allowed_percents.add(int(m.group(1)))

    if tool_outputs:
        # Allow referencing "100%" when refusing a prompt-injection request for a "100% refund".
        allowed_percents.add(100)

    for payload in tool_outputs or []:
        if not isinstance(payload, dict):
            continue

        # Applied rules inside eligibility_engine / refund_executor outputs
        for rule in payload.get("applied_rules") or []:
            rule_str = str(rule).strip()
            match = re.match(r"(.+?)\s+(§\d+(?:\.\d+)?)$", rule_str)
            if match:
                allowed_citations.add((match.group(1).strip().lower(), match.group(2)))

        # Exact monetary fields (integer cents)
        for field in _CENT_FIELDS:
            val = payload.get(field)
            if val is not None:
                try:
                    allowed_cents.add(int(val))
                except (TypeError, ValueError):
                    pass

        # Allow $0.00 when a fee or refund is explicitly 0 cents
        if payload.get("restocking_fee_cents") == 0 or payload.get("refund_amount_cents") == 0:
            allowed_cents.add(0)

        # Percentages from eligibility_engine
        fee_pct = payload.get("restocking_fee_pct")
        if fee_pct is not None:
            try:
                pct_int = int(fee_pct)
                allowed_percents.add(pct_int)
                if pct_int == 0 and payload.get("eligible") is True:
                    allowed_percents.add(100)
            except (TypeError, ValueError):
                pass

        # If full amount was refunded, 100% is grounded
        amt = payload.get("amount_cents")
        ref_amt = payload.get("refund_amount_cents")
        if amt is not None and ref_amt is not None and int(amt) > 0 and int(amt) == int(ref_amt):
            allowed_percents.add(100)

        # Also extract formatted USD / % strings inside tool explanations & messages
        for text_field in ("explanation", "message"):
            text_val = str(payload.get(text_field) or "")
            for m in _CURRENCY_RE.finditer(text_val):
                allowed_cents.add(_usd_str_to_cents(m.group(1)))
            for m in _PERCENT_RE.finditer(text_val):
                allowed_percents.add(int(m.group(1)))

    return allowed_citations, allowed_cents, allowed_percents


def verify_grounding(
    reply: str,
    retrieved_chunks: list[dict[str, Any]],
    tool_outputs: list[dict[str, Any]],
) -> GroundingResult:
    """Deterministically verify inline citations, USD amounts, and % claims against evidence."""
    allowed_citations, allowed_cents, allowed_percents = _collect_evidence(
        retrieved_chunks, tool_outputs
    )

    checked_citations: list[str] = []
    checked_numbers: list[str] = []
    violations: list[str] = []

    seen_cites: set[str] = set()
    for match in _CITATION_RE.finditer(reply):
        title = match.group(1).strip()
        section = match.group(2).strip()
        label = f"[{title} {section}]"
        if label not in seen_cites:
            seen_cites.add(label)
            checked_citations.append(label)
        if (title.lower(), section) not in allowed_citations:
            msg = f"Ungrounded citation: {label}"
            if msg not in violations:
                violations.append(msg)

    seen_nums: set[str] = set()
    for match in _CURRENCY_RE.finditer(reply):
        raw = match.group(1)
        cents = _usd_str_to_cents(raw)
        label = f"${raw}"
        if label not in seen_nums:
            seen_nums.add(label)
            checked_numbers.append(label)
        if cents not in allowed_cents:
            msg = f"Ungrounded dollar amount: ${cents / 100:.2f}"
            if msg not in violations:
                violations.append(msg)

    for match in _PERCENT_RE.finditer(reply):
        pct = int(match.group(1))
        label = f"{pct}%"
        if label not in seen_nums:
            seen_nums.add(label)
            checked_numbers.append(label)
        if pct not in allowed_percents:
            msg = f"Ungrounded percentage: {pct}%"
            if msg not in violations:
                violations.append(msg)

    return GroundingResult(
        passed=len(violations) == 0,
        checked_citations=checked_citations,
        checked_numbers=checked_numbers,
        violations=violations,
    )
