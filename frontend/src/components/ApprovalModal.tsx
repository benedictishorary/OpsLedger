import { AlertTriangle, CheckCircle2, KeyRound, PackageX, X } from "lucide-react";
import { formatUsd, type PendingApproval } from "../types";

interface Props {
  action: PendingApproval;
  submitting: boolean;
  onConfirm: () => void;
  onReject: () => void;
}

export function ApprovalModal({
  action,
  submitting,
  onConfirm,
  onReject,
}: Props) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-3 backdrop-blur-sm sm:p-4">
      <div className="max-h-[90dvh] w-full max-w-lg overflow-y-auto rounded-2xl border border-slate-700 bg-slate-900 p-4 shadow-2xl sm:p-6">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="rounded-lg bg-amber-500/15 p-2 text-amber-400">
              <AlertTriangle className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-lg font-semibold text-white">
                Confirm Refund Action
              </h2>
              <p className="text-xs text-slate-400">
                Human approval gate • Backend rules already verified
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={submitting}
            onClick={onReject}
            className="rounded-md p-1 text-slate-400 hover:bg-slate-800 hover:text-white disabled:opacity-50"
            aria-label="Close"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-5 space-y-3 rounded-xl border border-slate-800 bg-slate-950/60 p-4 text-sm">
          <div className="flex justify-between">
            <span className="text-slate-400">Order</span>
            <span className="font-mono font-semibold text-white">
              {action.order_id} ({action.item_name})
            </span>
          </div>
          <div className="flex justify-between">
            <span className="text-slate-400">Original Amount</span>
            <span className="font-mono text-slate-200">
              {formatUsd(action.order_amount_cents)}
            </span>
          </div>
          <div className="flex justify-between">
            <span className="text-slate-400">
              Restocking Fee ({action.restocking_fee_pct}%)
            </span>
            <span className="font-mono text-amber-300">
              -{formatUsd(action.restocking_fee_cents)}
            </span>
          </div>
          <div className="flex justify-between border-t border-slate-800 pt-2.5 text-base font-semibold">
            <span className="text-white">Refund Amount</span>
            <span className="font-mono text-emerald-400">
              {formatUsd(action.refund_amount_cents)}
            </span>
          </div>
        </div>

        {action.cancel_shipment && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-200">
            <PackageX className="h-4 w-4 shrink-0" />
            Pre-delivery shipment will be cancelled before calling the refund
            gateway.
          </div>
        )}

        <div className="mt-3 space-y-2 text-xs">
          <div className="flex items-center gap-1.5 text-slate-400">
            <KeyRound className="h-3.5 w-3.5 shrink-0 text-indigo-400" />
            <span>Idempotency key:</span>
            <code className="truncate rounded bg-slate-800 px-1.5 py-0.5 text-[11px] text-indigo-200">
              {action.idempotency_key}
            </code>
          </div>
          <p className="text-slate-300">{action.explanation}</p>
          <div className="flex flex-wrap gap-1.5">
            {action.applied_rules.map((rule) => (
              <span
                key={rule}
                className="rounded-full border border-indigo-500/30 bg-indigo-500/10 px-2 py-0.5 text-[11px] text-indigo-200"
              >
                {rule}
              </span>
            ))}
          </div>
        </div>

        {action.chaos_mode && (
          <div className="mt-3 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
            Chaos Mode is ON. Gateway faults will trigger bounded retries and
            compensation/escalation if retries are exhausted.
          </div>
        )}

        <div className="mt-6 flex items-center justify-end gap-3">
          <button
            type="button"
            disabled={submitting}
            onClick={onReject}
            className="rounded-lg border border-slate-700 px-4 py-2 text-sm font-medium text-slate-200 transition hover:bg-slate-800 disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={submitting}
            onClick={onConfirm}
            className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-50"
          >
            <CheckCircle2 className="h-4 w-4" />
            {submitting ? "Executing..." : "Confirm Refund"}
          </button>
        </div>
      </div>
    </div>
  );
}
