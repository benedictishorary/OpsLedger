---
doc_id: 02_shipping_and_sla
title: Shipping and SLA
effective_date: "2025-03-01"
---

## §1.1 Delivery SLAs
Standard shipping delivers within 5 business days of dispatch. Express shipping delivers within 2 business days of dispatch.

## §2.1 Pre-Delivery Cancellation
If a customer requests a refund for an order whose shipment status is `pending`, `processing`, or `in_transit`, the shipment must be cancelled before issuing the refund. Because the item has not been delivered, days since delivery is treated as 0.

## §2.2 Partial Failure and Compensation Rule
Refund payment gateway calls use bounded retries with exponential backoff (up to 3 attempts total). If shipment cancellation succeeds but the refund gateway times out after all retries, the system must NOT leave a silent half-finished state:
1. Do not create a refund record in the database.
2. Mark the order status as `refund_failed_escalated`.
3. Write a `COMPENSATION_ESCALATION` record to the audit log with a unique escalation reference ID (e.g., `ESC-XXXXXXXX`).
4. Explicitly inform the customer/operator that the shipment was cancelled, the refund timed out after retries, and the case has been escalated with the reference ID.
