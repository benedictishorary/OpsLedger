---
doc_id: 07_return_condition_and_restocking
title: Return Condition and Restocking
effective_date: "2025-01-01"
---

## §1.1 Return Condition Baseline
Eligible unopened returns submitted within the applicable 0%-fee window receive a full refund with no restocking fee deducted.

## §1.2 Deterministic Fee Calculation
All restocking fees are calculated strictly in integer cents by the backend eligibility engine using standard half-up integer rounding (`(amount_cents * fee_pct + 50) // 100`). The resulting refund amount equals `amount_cents - restocking_fee_cents`.
