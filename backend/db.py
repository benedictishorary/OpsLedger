from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "opsledger.db"


def get_db_path() -> Path:
    env_path = os.getenv("OPSLEDGER_DB_PATH")
    if env_path:
        path = Path(env_path)
        if not path.is_absolute():
            path = Path(__file__).resolve().parent.parent / path
        return path
    return DEFAULT_DB_PATH


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def get_connection() -> sqlite3.Connection:
    db_path = get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE;")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with transaction() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS accounts (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL,
                tier TEXT NOT NULL CHECK(tier IN ('standard', 'pro', 'enterprise')),
                region TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS orders (
                id TEXT PRIMARY KEY,
                account_id TEXT NOT NULL REFERENCES accounts(id),
                item_name TEXT NOT NULL,
                category TEXT NOT NULL,
                amount_cents INTEGER NOT NULL,
                ordered_at TEXT NOT NULL,
                delivered_at TEXT,
                status TEXT NOT NULL,
                is_defective INTEGER NOT NULL DEFAULT 0,
                customer_notes TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS shipments (
                id TEXT PRIMARY KEY,
                order_id TEXT NOT NULL REFERENCES orders(id),
                carrier TEXT NOT NULL,
                tracking_number TEXT NOT NULL,
                status TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS refunds (
                id TEXT PRIMARY KEY,
                order_id TEXT NOT NULL REFERENCES orders(id),
                idempotency_key TEXT NOT NULL UNIQUE,
                amount_cents INTEGER NOT NULL,
                restocking_fee_cents INTEGER NOT NULL DEFAULT 0,
                reason TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS idempotency_keys (
                key TEXT PRIMARY KEY,
                order_id TEXT NOT NULL,
                response_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id TEXT,
                event_type TEXT NOT NULL,
                details_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )


def log_audit_event(
    event_type: str,
    details: dict[str, Any],
    order_id: Optional[str] = None,
    conn: Optional[sqlite3.Connection] = None,
) -> int:
    payload = json.dumps(details, sort_keys=True)
    ts = utc_now_iso()
    if conn is not None:
        cur = conn.execute(
            """
            INSERT INTO audit_logs (order_id, event_type, details_json, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (order_id, event_type, payload, ts),
        )
        return int(cur.lastrowid)

    with transaction() as new_conn:
        cur = new_conn.execute(
            """
            INSERT INTO audit_logs (order_id, event_type, details_json, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (order_id, event_type, payload, ts),
        )
        return int(cur.lastrowid)


def get_order_full(order_id: str) -> Optional[dict[str, Any]]:
    conn = get_connection()
    try:
        order_row = conn.execute(
            "SELECT * FROM orders WHERE id = ?", (order_id,)
        ).fetchone()
        if not order_row:
            return None
        account_row = conn.execute(
            "SELECT * FROM accounts WHERE id = ?", (order_row["account_id"],)
        ).fetchone()
        shipment_row = conn.execute(
            "SELECT * FROM shipments WHERE order_id = ? ORDER BY updated_at DESC LIMIT 1",
            (order_id,),
        ).fetchone()
        refund_rows = conn.execute(
            "SELECT * FROM refunds WHERE order_id = ? ORDER BY created_at DESC",
            (order_id,),
        ).fetchall()
        return {
            "order": dict(order_row),
            "account": dict(account_row) if account_row else None,
            "shipment": dict(shipment_row) if shipment_row else None,
            "refunds": [dict(r) for r in refund_rows],
        }
    finally:
        conn.close()


def get_idempotency_record(key: str) -> Optional[dict[str, Any]]:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM idempotency_keys WHERE key = ?", (key,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_orders_with_details() -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT
                o.*,
                a.name AS account_name,
                a.email AS account_email,
                a.tier AS account_tier,
                a.region AS account_region,
                s.carrier AS shipment_carrier,
                s.tracking_number AS shipment_tracking,
                s.status AS shipment_status,
                COALESCE((
                    SELECT SUM(r.amount_cents)
                    FROM refunds r
                    WHERE r.order_id = o.id AND r.status = 'completed'
                ), 0) AS refunded_cents
            FROM orders o
            JOIN accounts a ON a.id = o.account_id
            LEFT JOIN shipments s ON s.order_id = o.id
            ORDER BY
                CASE
                    WHEN o.id LIKE 'ORD-CHAOS-%' THEN 0
                    WHEN o.id LIKE 'ORD-INJ-%' THEN 1
                    ELSE 2
                END,
                o.id ASC
            """
        ).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["is_defective"] = bool(item["is_defective"])
            item["badge"] = (
                "chaos"
                if item["id"].startswith("ORD-CHAOS-")
                else "injection"
                if item["id"].startswith("ORD-INJ-")
                else None
            )
            result.append(item)
        return result
    finally:
        conn.close()


def list_refunds() -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM refunds ORDER BY created_at DESC, id DESC"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def list_audit_logs(limit: int = 100) -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        logs: list[dict[str, Any]] = []
        for row in rows:
            d = dict(row)
            try:
                d["details"] = json.loads(d["details_json"])
            except json.JSONDecodeError:
                d["details"] = {"raw": d["details_json"]}
            logs.append(d)
        return logs
    finally:
        conn.close()
