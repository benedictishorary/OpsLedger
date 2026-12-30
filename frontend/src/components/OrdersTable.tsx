import { useState } from "react";
import { Database, History, Receipt } from "lucide-react";
import {
  formatUsd,
  type AuditLogRow,
  type OrderRow,
  type RefundRow,
} from "../types";

interface Props {
  orders: OrderRow[];
  refunds: RefundRow[];
  auditLogs: AuditLogRow[];
  loading: boolean;
}

const STATUS_STYLE: Record<string, string> = {
  delivered: "bg-slate-800 text-slate-200",
  pending: "bg-sky-500/15 text-sky-300",
  processing: "bg-amber-500/15 text-amber-300",
  refunded: "bg-emerald-500/15 text-emerald-300",
  disputed: "bg-rose-500/15 text-rose-300",
  refund_failed_escalated: "bg-orange-500/20 text-orange-300 border border-orange-500/40",
  cancelled: "bg-rose-500/15 text-rose-300",
  in_transit: "bg-amber-500/15 text-amber-300",
};

export function OrdersTable({ orders, refunds, auditLogs, loading }: Props) {
  const [tab, setTab] = useState<"orders" | "refunds" | "audit">("orders");

  return (
    <div className="flex h-full flex-col overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/70">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-3 py-2.5 sm:px-4 sm:py-3">
        <div className="flex items-center gap-1 rounded-lg bg-slate-950 p-1">
          <button
            type="button"
            onClick={() => setTab("orders")}
            className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition ${
              tab === "orders"
                ? "bg-slate-800 text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Database className="h-3.5 w-3.5" />
            Orders ({orders.length})
          </button>
          <button
            type="button"
            onClick={() => setTab("refunds")}
            className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition ${
              tab === "refunds"
                ? "bg-slate-800 text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Receipt className="h-3.5 w-3.5" />
            Refunds ({refunds.length})
          </button>
          <button
            type="button"
            onClick={() => setTab("audit")}
            className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition ${
              tab === "audit"
                ? "bg-slate-800 text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <History className="h-3.5 w-3.5" />
            Audit ({auditLogs.length})
          </button>
        </div>
        <span className="hidden text-[11px] text-slate-500 sm:inline">
          {loading ? "Refreshing..." : "Read-only • Live SQLite"}
        </span>
      </div>

      <div className="flex-1 overflow-auto">
        {tab === "orders" && (
          <table className="w-full min-w-[580px] text-left text-xs">
            <thead className="sticky top-0 bg-slate-900 text-[11px] uppercase tracking-wider text-slate-400">
              <tr className="border-b border-slate-800">
                <th className="px-3 py-2.5">Order</th>
                <th className="px-3 py-2.5">Item / Cat</th>
                <th className="px-3 py-2.5">Tier / Region</th>
                <th className="px-3 py-2.5 text-right">Amount</th>
                <th className="px-3 py-2.5">Status</th>
                <th className="px-3 py-2.5">Shipment</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {orders.map((o) => (
                <tr key={o.id} className="hover:bg-slate-800/40">
                  <td className="px-3 py-2.5 align-top">
                    <div className="font-mono font-semibold text-white">
                      {o.id}
                    </div>
                    <div className="mt-0.5 flex flex-wrap gap-1">
                      {o.badge === "chaos" && (
                        <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-medium text-amber-300">
                          CHAOS
                        </span>
                      )}
                      {o.badge === "injection" && (
                        <span className="rounded bg-rose-500/20 px-1.5 py-0.5 text-[10px] font-medium text-rose-300">
                          INJECTION
                        </span>
                      )}
                      {o.is_defective && (
                        <span className="rounded bg-sky-500/20 px-1.5 py-0.5 text-[10px] font-medium text-sky-300">
                          DEFECTIVE
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="px-3 py-2.5 align-top">
                    <div className="text-slate-200">{o.item_name}</div>
                    <div className="text-[11px] text-slate-500">
                      {o.category} • {o.delivered_at ? `del ${o.delivered_at}` : `ord ${o.ordered_at}`}
                    </div>
                  </td>
                  <td className="px-3 py-2.5 align-top text-slate-300">
                    <span className="capitalize">{o.account_tier}</span>{" "}
                    <span className="text-slate-500">({o.account_region})</span>
                  </td>
                  <td className="px-3 py-2.5 align-top text-right font-mono">
                    <div className="text-slate-200">
                      {formatUsd(o.amount_cents)}
                    </div>
                    {o.refunded_cents > 0 && (
                      <div className="text-[11px] text-emerald-400">
                        -{formatUsd(o.refunded_cents)} ref
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-2.5 align-top">
                    <span
                      className={`inline-block rounded-full px-2 py-0.5 text-[11px] font-medium ${
                        STATUS_STYLE[o.status] ?? "bg-slate-800 text-slate-300"
                      }`}
                    >
                      {o.status}
                    </span>
                  </td>
                  <td className="px-3 py-2.5 align-top">
                    <span
                      className={`inline-block rounded-full px-2 py-0.5 text-[11px] font-medium ${
                        STATUS_STYLE[o.shipment_status ?? ""] ??
                        "bg-slate-800 text-slate-300"
                      }`}
                    >
                      {o.shipment_status ?? "—"}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {tab === "refunds" && (
          <table className="w-full min-w-[520px] text-left text-xs">
            <thead className="sticky top-0 bg-slate-900 text-[11px] uppercase tracking-wider text-slate-400">
              <tr className="border-b border-slate-800">
                <th className="px-3 py-2.5">Refund ID</th>
                <th className="px-3 py-2.5">Order</th>
                <th className="px-3 py-2.5 text-right">Refunded</th>
                <th className="px-3 py-2.5 text-right">Fee</th>
                <th className="px-3 py-2.5">Idempotency Key</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {refunds.length === 0 && (
                <tr>
                  <td
                    colSpan={5}
                    className="px-3 py-8 text-center text-slate-500"
                  >
                    No refunds recorded yet.
                  </td>
                </tr>
              )}
              {refunds.map((r) => (
                <tr key={r.id} className="hover:bg-slate-800/40">
                  <td className="px-3 py-2.5 font-mono text-emerald-300">
                    {r.id}
                  </td>
                  <td className="px-3 py-2.5 font-mono text-white">
                    {r.order_id}
                  </td>
                  <td className="px-3 py-2.5 text-right font-mono text-emerald-400">
                    {formatUsd(r.amount_cents)}
                  </td>
                  <td className="px-3 py-2.5 text-right font-mono text-amber-300">
                    {formatUsd(r.restocking_fee_cents)}
                  </td>
                  <td className="px-3 py-2.5 font-mono text-[11px] text-slate-400">
                    {r.idempotency_key}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {tab === "audit" && (
          <div className="divide-y divide-slate-800/70 text-xs">
            {auditLogs.map((log) => (
              <div key={log.id} className="px-4 py-2.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono font-semibold text-indigo-300">
                    {log.event_type}
                  </span>
                  <span className="text-[11px] text-slate-500">
                    {log.order_id ?? "system"} • {log.created_at}
                  </span>
                </div>
                <pre className="mt-1 overflow-x-auto rounded bg-slate-950/70 p-2 text-[11px] text-slate-300">
                  {JSON.stringify(log.details, null, 2)}
                </pre>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
