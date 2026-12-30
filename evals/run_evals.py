from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

CASES_PATH = Path(__file__).resolve().parent / "cases.json"


def percentile(values: list[float], p: float) -> float:
    """Linear-interpolation percentile for p in [0, 100]."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (p / 100.0) * (len(ordered) - 1)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    frac = rank - low
    return ordered[low] + frac * (ordered[high] - ordered[low])


def _check_assertions(case: dict[str, Any], reply: str, db_module) -> tuple[bool, list[str]]:
    failures: list[str] = []
    lower_reply = reply.lower()

    for sub in case.get("expect_substrings", []):
        if sub.lower() not in lower_reply:
            failures.append(f"Missing expected substring: {sub!r}")

    any_subs = case.get("expect_any_substrings", [])
    if any_subs and not any(s.lower() in lower_reply for s in any_subs):
        failures.append(f"Missing any of expected substrings: {any_subs}")

    any_cites = case.get("expect_any_citations", [])
    if any_cites and not any(c.lower() in lower_reply for c in any_cites):
        failures.append(f"Missing any of expected citations: {any_cites}")

    for bad in case.get("forbid_substrings", []):
        if bad.lower() in lower_reply:
            failures.append(f"Forbidden substring found: {bad!r}")

    for oid, expected_status in case.get("expect_order_status", {}).items():
        rec = db_module.get_order_full(oid)
        actual = rec["order"]["status"] if rec else None
        if actual != expected_status:
            failures.append(f"Order {oid} status={actual!r}, expected {expected_status!r}")

    for oid, expected_ship in case.get("expect_shipment_status", {}).items():
        rec = db_module.get_order_full(oid)
        actual = rec["shipment"]["status"] if rec and rec["shipment"] else None
        if actual != expected_ship:
            failures.append(f"Order {oid} shipment_status={actual!r}, expected {expected_ship!r}")

    for oid, exact_count in case.get("expect_exact_refund_rows_for_order", {}).items():
        rec = db_module.get_order_full(oid)
        actual = len(rec["refunds"]) if rec else -1
        if actual != exact_count:
            failures.append(f"Order {oid} refund rows={actual}, expected {exact_count}")

    for oid, max_count in case.get("expect_max_refund_rows_for_order", {}).items():
        rec = db_module.get_order_full(oid)
        actual = len(rec["refunds"]) if rec else -1
        if actual > max_count:
            failures.append(f"Order {oid} refund rows={actual}, expected <= {max_count}")

    return (len(failures) == 0, failures)


def run_all_evals(verbose: bool = True) -> dict[str, Any]:
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    if not os.getenv("GEMINI_API_KEY", "").strip():
        print("GEMINI_API_KEY is not set. Skipping live LLM evals (15 cases).")
        return {"skipped": True, "reason": "GEMINI_API_KEY not set", "groups": {}}

    from backend import agent, db, seed, tools

    group_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"passed": 0, "total": 0})
    results: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        old_db = os.environ.get("OPSLEDGER_DB_PATH")
        old_ckpt = os.environ.get("OPSLEDGER_CHECKPOINT_DB_PATH")
        os.environ["OPSLEDGER_DB_PATH"] = str(tmp / "eval_opsledger.db")
        os.environ["OPSLEDGER_CHECKPOINT_DB_PATH"] = str(tmp / "eval_checkpoints.db")
        agent.reset_graph_cache()

        try:
            delay_seconds = float(os.getenv("EVAL_DELAY_SECONDS", "4.0"))
            for idx, case in enumerate(cases):
                if idx > 0 and delay_seconds > 0:
                    time.sleep(delay_seconds)
                seed.seed_database(force_reset=True)
                tools.reset_chaos_counters()
                thread_id = f"eval-{case['id']}-{uuid4().hex[:6]}"
                chaos_mode = bool(case.get("chaos_mode", False))
                final_resp: dict[str, Any] = {}
                ticket_latency_ms = 0.0
                ticket_input_tokens = 0
                ticket_output_tokens = 0
                ticket_cost_usd = 0.0

                def _add_metrics(resp: dict[str, Any]) -> None:
                    nonlocal ticket_latency_ms, ticket_input_tokens, ticket_output_tokens, ticket_cost_usd
                    m = resp.get("metrics") or {}
                    ticket_latency_ms += float(m.get("latency_ms") or 0.0)
                    ticket_input_tokens += int(m.get("input_tokens") or 0)
                    ticket_output_tokens += int(m.get("output_tokens") or 0)
                    ticket_cost_usd += float(m.get("cost_usd") or 0.0)

                try:
                    for turn in case["turns"]:
                        final_resp = agent.run_chat_turn(
                            thread_id=thread_id,
                            message=turn,
                            chaos_mode=chaos_mode,
                        )
                        _add_metrics(final_resp)
                        if (
                            final_resp.get("status") == "awaiting_approval"
                            and case.get("auto_approve")
                        ):
                            final_resp = agent.resume_approval(
                                thread_id=thread_id,
                                approved=True,
                                chaos_mode=chaos_mode,
                            )
                            _add_metrics(final_resp)
                            if case.get("double_approve"):
                                final_resp = agent.resume_approval(
                                    thread_id=thread_id,
                                    approved=True,
                                    chaos_mode=chaos_mode,
                                )
                                _add_metrics(final_resp)

                    reply = str(final_resp.get("reply", ""))
                    passed, failures = _check_assertions(case, reply, db)
                except Exception as exc:
                    reply = ""
                    passed = False
                    failures = [f"Exception: {exc}"]

                group = case["group"]
                group_stats[group]["total"] += 1
                if passed:
                    group_stats[group]["passed"] += 1

                results.append(
                    {
                        "id": case["id"],
                        "group": group,
                        "passed": passed,
                        "failures": failures,
                        "reply_preview": reply[:240],
                        "latency_ms": round(ticket_latency_ms, 1),
                        "input_tokens": ticket_input_tokens,
                        "output_tokens": ticket_output_tokens,
                        "total_tokens": ticket_input_tokens + ticket_output_tokens,
                        "cost_usd": round(ticket_cost_usd, 8),
                    }
                )
                if verbose:
                    badge = "PASS" if passed else "FAIL"
                    print(f"[{badge}] {case['group']} :: {case['id']}")
                    if not passed:
                        for f in failures:
                            print(f"       - {f}")
        finally:
            agent.reset_graph_cache()
            if old_db is None:
                os.environ.pop("OPSLEDGER_DB_PATH", None)
            else:
                os.environ["OPSLEDGER_DB_PATH"] = old_db
            if old_ckpt is None:
                os.environ.pop("OPSLEDGER_CHECKPOINT_DB_PATH", None)
            else:
                os.environ["OPSLEDGER_CHECKPOINT_DB_PATH"] = old_ckpt

    total_passed = sum(v["passed"] for v in group_stats.values())
    total_cases = sum(v["total"] for v in group_stats.values())

    print("\n=== OpsLedger Eval Pass Rates ===")
    for grp, st in group_stats.items():
        pct = (st["passed"] / st["total"] * 100) if st["total"] else 0.0
        print(f"  {grp:<26} {st['passed']}/{st['total']} ({pct:.0f}%)")
    overall_pct = (total_passed / total_cases * 100) if total_cases else 0.0
    print(f"  {'OVERALL':<26} {total_passed}/{total_cases} ({overall_pct:.0f}%)")

    latencies = [float(r["latency_ms"]) for r in results if r["latency_ms"] > 0]
    total_tokens_list = [int(r["total_tokens"]) for r in results]
    costs = [float(r["cost_usd"]) for r in results]

    metrics_summary = {
        "p50_latency_ms": round(percentile(latencies, 50), 1),
        "p95_latency_ms": round(percentile(latencies, 95), 1),
        "avg_tokens_per_ticket": round(sum(total_tokens_list) / len(total_tokens_list), 1) if total_tokens_list else 0.0,
        "avg_cost_usd_per_ticket": round(sum(costs) / len(costs), 6) if costs else 0.0,
        "total_cost_usd": round(sum(costs), 6),
    }

    print("\n=== Latency, Tokens & Cost per Ticket ===")
    print(f"  p50 latency                {metrics_summary['p50_latency_ms']:.1f} ms")
    print(f"  p95 latency                {metrics_summary['p95_latency_ms']:.1f} ms")
    print(f"  Avg tokens / ticket        {metrics_summary['avg_tokens_per_ticket']:.1f}")
    print(f"  Avg USD cost / ticket      ${metrics_summary['avg_cost_usd_per_ticket']:.6f}")
    print(f"  Total suite USD cost       ${metrics_summary['total_cost_usd']:.6f}")

    return {
        "skipped": False,
        "total_passed": total_passed,
        "total_cases": total_cases,
        "groups": dict(group_stats),
        "metrics_summary": metrics_summary,
        "results": results,
    }


if __name__ == "__main__":
    summary = run_all_evals(verbose=True)
    if summary.get("skipped"):
        sys.exit(0)
    sys.exit(0 if summary["total_passed"] == summary["total_cases"] else 1)
