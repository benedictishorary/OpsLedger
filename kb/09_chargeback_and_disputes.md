---
doc_id: 09_chargeback_and_disputes
title: Chargeback and Disputes
effective_date: "2025-07-01"
---

## §1.1 Disputed Orders
Orders with `status = 'disputed'` (active chargeback or payment dispute) must never be refunded through support tools. They must be blocked from automatic refund and escalated to the Disputes team.

## §1.2 Double-Refund Prohibition and Idempotency
An order that already has a completed refund cannot be refunded a second time. Every refund execution requires a unique idempotency key persisted in the database so that duplicate clicks, network retries, or repeated tool calls return the original result without creating a second refund.
