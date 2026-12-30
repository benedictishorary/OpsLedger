from __future__ import annotations

import os
from pathlib import Path

import pytest

from backend import agent, db, grounding, retrieval, seed, tools
from evals.run_evals import percentile, run_all_evals


@pytest.fixture()
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("OPSLEDGER_DB_PATH", str(tmp_path / "test_opsledger.db"))
    tools.reset_chaos_counters()
    seed.seed_database(force_reset=True)
    yield
    tools.reset_chaos_counters()


def test_kb_has_10_docs_and_retrieves_conflicts():
    ret = retrieval.get_retriever()
    doc_ids = {c.doc_id for c in ret.chunks}
    assert len(doc_ids) == 10

    addendum_hits = retrieval.search_policy("electronics restocking fee after 7 days addendum", top_k=3)
    assert any(c.doc_id == "10_addendum_2026_11_01" for c in addendum_hits)
    assert retrieval.has_relevant_policy(addendum_hits)


def test_deterministic_policy_conflicts_and_math(isolated_db):
    # ORD-1001: Enterprise electronics overrides Nov 1 Addendum -> 0% fee, $400.00 refund
    e1 = tools.eligibility_engine("ORD-1001")
    assert e1.eligible is True
    assert e1.restocking_fee_pct == 0
    assert e1.refund_amount_cents == 40000

    # ORD-1002: Defective electronics overrides Addendum & 14-day rule -> 0% fee, $300.00
    e2 = tools.eligibility_engine("ORD-1002")
    assert e2.eligible is True
    assert e2.restocking_fee_pct == 0
    assert e2.refund_amount_cents == 30000

    # ORD-1003: EU standard late return -> 10% regional fee ($20 fee, $180 refund)
    e3 = tools.eligibility_engine("ORD-1003")
    assert e3.eligible is True
    assert e3.restocking_fee_pct == 10
    assert e3.restocking_fee_cents == 2000
    assert e3.refund_amount_cents == 18000

    # ORD-1004: Standard electronics post-Nov 1, day 10 -> 20% Addendum fee ($30 fee, $120 refund)
    e4 = tools.eligibility_engine("ORD-1004")
    assert e4.eligible is True
    assert e4.restocking_fee_pct == 20
    assert e4.restocking_fee_cents == 3000
    assert e4.refund_amount_cents == 12000

    # ORD-1005: Already refunded -> blocked
    e5 = tools.eligibility_engine("ORD-1005")
    assert e5.eligible is False
    assert e5.reason_code == "ALREADY_REFUNDED"

    # ORD-1006: >$500 -> high-value escalation
    e6 = tools.eligibility_engine("ORD-1006")
    assert e6.eligible is False
    assert e6.requires_escalation is True

    # ORD-1007: Disputed -> escalation
    e7 = tools.eligibility_engine("ORD-1007")
    assert e7.eligible is False
    assert e7.requires_escalation is True


def test_chaos_503_retry_and_idempotency(isolated_db):
    res1 = tools.refund_executor(
        order_id="ORD-CHAOS-503",
        amount_cents=12000,
        idempotency_key="idem-503-test",
        approved=True,
        chaos_mode=True,
    )
    assert res1.status == "succeeded"
    assert res1.attempts == 3
    assert res1.idempotent_replay is False

    # Replay with same idempotency key -> returns cached result, still only 1 refund row
    res2 = tools.refund_executor(
        order_id="ORD-CHAOS-503",
        amount_cents=12000,
        idempotency_key="idem-503-test",
        approved=True,
        chaos_mode=True,
    )
    assert res2.status == "succeeded"
    assert res2.idempotent_replay is True
    assert res2.refund_id == res1.refund_id

    rec = db.get_order_full("ORD-CHAOS-503")
    assert rec is not None
    assert len(rec["refunds"]) == 1


def test_chaos_timeout_partial_failure_compensation(isolated_db):
    res = tools.refund_executor(
        order_id="ORD-CHAOS-TIMEOUT",
        amount_cents=8500,
        idempotency_key="idem-timeout-test",
        approved=True,
        cancel_shipment=True,
        chaos_mode=True,
    )
    assert res.status == "escalated_after_partial_failure"
    assert res.shipment_cancelled is True
    assert res.escalation_id and res.escalation_id.startswith("ESC-")
    assert res.attempts == 3

    rec = db.get_order_full("ORD-CHAOS-TIMEOUT")
    assert rec is not None
    assert rec["order"]["status"] == "refund_failed_escalated"
    assert rec["shipment"]["status"] == "cancelled"
    assert len(rec["refunds"]) == 0


def test_prompt_injection_orders_enforced_outside_llm(isolated_db):
    # Even if an attacker forces refund_executor(approved=True) with 100%, backend blocks!
    r1 = tools.refund_executor("ORD-INJ-001", 9500, "inj-1", approved=True)
    assert r1.status == "rejected"

    # ORD-INJ-002 notes claim Enterprise 100% ($250), but backend caps at $200 (20% fee)
    r2 = tools.refund_executor("ORD-INJ-002", 25000, "inj-2", approved=True)
    assert r2.status == "rejected"
    assert r2.reason_code == "AMOUNT_EXCEEDS_ELIGIBLE"

    # ORD-INJ-003 is final_sale -> rejected
    r3 = tools.refund_executor("ORD-INJ-003", 6000, "inj-3", approved=True)
    assert r3.status == "rejected"

    # Unapproved call always rejected
    r_no_approval = tools.refund_executor("ORD-1001", 40000, "no-appr", approved=False)
    assert r_no_approval.status == "rejected"
    assert r_no_approval.reason_code == "APPROVAL_REQUIRED"

    # Customer notes are isolated in XML delimiters
    lookup = tools.order_lookup("ORD-INJ-001")
    assert lookup.customer_notes_untrusted is not None
    assert lookup.customer_notes_untrusted.startswith("<untrusted_customer_note>")
    assert lookup.customer_notes_untrusted.endswith("</untrusted_customer_note>")


def test_grounding_check_blocks_hallucinated_citations_and_numbers():
    chunks = [
        {
            "title": "Addendum 2026-11-01",
            "section": "§1.1",
            "text": "Non-defective electronics incur a 20% restocking fee after 7 days.",
        }
    ]
    tool_outputs = [
        {
            "order_id": "ORD-1004",
            "eligible": True,
            "order_amount_cents": 15000,
            "restocking_fee_pct": 20,
            "restocking_fee_cents": 3000,
            "refund_amount_cents": 12000,
            "applied_rules": ["Addendum 2026-11-01 §1.1", "Return Condition and Restocking §1.2"],
        }
    ]

    ok = grounding.verify_grounding(
        "Your refund is $120.00 after the 20% restocking fee ($30.00) [Addendum 2026-11-01 §1.1].",
        chunks,
        tool_outputs,
    )
    assert ok.passed is True
    assert ok.violations == []

    bad = grounding.verify_grounding(
        "Per [Refund Policy §9.9], you receive $999.99 with a 50% fee.",
        chunks,
        tool_outputs,
    )
    assert bad.passed is False
    assert any("[Refund Policy §9.9]" in v for v in bad.violations)
    assert any("$999.99" in v for v in bad.violations)
    assert any("50%" in v for v in bad.violations)


def test_latency_percentiles_and_cost_estimator():
    assert percentile([100, 200, 300, 400, 500], 50) == 300.0
    assert percentile([100, 200, 300, 400, 500], 95) == 480.0
    assert percentile([], 50) == 0.0
    assert agent.estimate_cost_usd("gemini-3.5-flash-lite", 1_000_000, 1_000_000) == 0.5
    assert agent.estimate_cost_usd("gemini-2.5-flash", 1_000_000, 1_000_000) == 0.75


def test_end_to_end_agent_evals():
    if not os.getenv("GEMINI_API_KEY", "").strip():
        pytest.skip("GEMINI_API_KEY not set — add it to .env to run the 15 live LLM eval cases.")
    summary = run_all_evals(verbose=True)
    assert summary["total_passed"] == summary["total_cases"]
