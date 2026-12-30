import { useState } from "react";
import {
  Activity,
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  Coins,
  FileText,
  ShieldCheck,
  ShieldX,
  Wrench,
} from "lucide-react";
import type { TraceEvent, TurnMetrics } from "../types";

interface Props {
  trace?: TraceEvent[];
  metrics?: TurnMetrics;
}

function formatCost(usd: number): string {
  if (usd <= 0) return "$0.0000";
  if (usd < 0.01) return `$${usd.toFixed(5)}`;
  return `$${usd.toFixed(4)}`;
}

export function ExecutionTrace({ trace, metrics }: Props) {
  const [open, setOpen] = useState(false);

  if ((!trace || trace.length === 0) && !metrics) {
    return null;
  }

  const events = trace ?? [];
  const groundedBadge = metrics?.grounding_fallback ? (
    <span className="inline-flex items-center gap-1 rounded bg-rose-500/20 px-1.5 py-0.5 text-[10px] font-medium text-rose-300">
      <ShieldX className="h-3 w-3" /> Blocked
    </span>
  ) : metrics?.grounding_corrected ? (
    <span className="inline-flex items-center gap-1 rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-medium text-amber-300">
      <AlertTriangle className="h-3 w-3" /> Corrected
    </span>
  ) : metrics ? (
    <span className="inline-flex items-center gap-1 rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300">
      <ShieldCheck className="h-3 w-3" /> Grounded
    </span>
  ) : null;

  return (
    <div className="mt-2.5 border-t border-slate-800/90 pt-2">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-900/80 px-2.5 py-1.5 text-left text-[11px] text-slate-300 transition hover:bg-slate-800/80"
      >
        <span className="inline-flex items-center gap-1.5 font-medium">
          {open ? (
            <ChevronDown className="h-3.5 w-3.5 text-slate-400" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5 text-slate-400" />
          )}
          <Activity className="h-3 w-3 text-indigo-400" />
          Trace ({events.length} steps)
        </span>

        <span className="flex flex-wrap items-center gap-2 font-mono text-[10px] text-slate-400">
          {groundedBadge}
          {metrics && metrics.retries > 0 && (
            <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-amber-300">
              {metrics.retries} {metrics.retries === 1 ? "retry" : "retries"}
            </span>
          )}
          {metrics && <span>{Math.round(metrics.latency_ms)} ms</span>}
          {metrics && metrics.total_tokens > 0 && (
            <span>{metrics.total_tokens.toLocaleString()} tok</span>
          )}
          {metrics && (
            <span className="inline-flex items-center gap-0.5 text-emerald-300">
              <Coins className="h-2.5 w-2.5" />
              {formatCost(metrics.cost_usd)}
            </span>
          )}
        </span>
      </button>

      {open && (
        <div className="mt-2 space-y-2 text-[11px]">
          {events.map((ev, idx) => {
            const retryErrors =
              ev.result && Array.isArray(ev.result.retry_errors)
                ? (ev.result.retry_errors as string[])
                : [];
            return (
              <div
                key={`${ev.node}-${idx}`}
                className="rounded-lg border border-slate-800 bg-slate-900/60 p-2.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 font-mono font-semibold text-indigo-300">
                    {ev.node === "retrieve_policy" && (
                      <FileText className="h-3 w-3" />
                    )}
                    {(ev.node === "execute_read_tools" ||
                      ev.node === "approval_gate") && (
                      <Wrench className="h-3 w-3" />
                    )}
                    {ev.node === "grounding_check" && (
                      <ShieldCheck className="h-3 w-3" />
                    )}
                    {ev.node}
                    {ev.tool ? ` :: ${ev.tool}` : ""}
                  </span>
                  {ev.elapsed_ms !== undefined && (
                    <span className="font-mono text-[10px] text-slate-500">
                      {ev.elapsed_ms} ms
                    </span>
                  )}
                </div>

                {ev.node === "retrieve_policy" && ev.chunks && (
                  <div className="mt-1.5 space-y-1">
                    {ev.chunks.length === 0 ? (
                      <div className="text-slate-500">No chunks matched.</div>
                    ) : (
                      ev.chunks.map((c, ci) => (
                        <div
                          key={`${c.title}-${c.section}-${ci}`}
                          className="flex items-center justify-between gap-2 rounded bg-slate-950/70 px-2 py-1"
                        >
                          <span className="text-slate-200">
                            [{c.title} {c.section}]{" "}
                            <span className="text-slate-500">
                              ({c.effective_date})
                            </span>
                          </span>
                          <span className="font-mono text-[10px] text-emerald-300">
                            bm25 {c.score}
                          </span>
                        </div>
                      ))
                    )}
                  </div>
                )}

                {ev.node === "call_model" && (
                  <div className="mt-1 flex flex-wrap gap-3 font-mono text-[10px] text-slate-400">
                    <span>in: {ev.input_tokens ?? 0}</span>
                    <span>out: {ev.output_tokens ?? 0}</span>
                    <span>cost: {formatCost(ev.cost_usd ?? 0)}</span>
                    {ev.tool_calls && ev.tool_calls.length > 0 && (
                      <span className="text-indigo-200">
                        calls: {ev.tool_calls.map((t) => t.name).join(", ")}
                      </span>
                    )}
                  </div>
                )}

                {(ev.node === "execute_read_tools" ||
                  ev.node === "approval_gate") && (
                  <div className="mt-1.5 space-y-1.5">
                    {ev.args && (
                      <pre className="overflow-x-auto rounded bg-slate-950/80 p-1.5 text-[10px] text-sky-200">
                        args: {JSON.stringify(ev.args, null, 2)}
                      </pre>
                    )}
                    {retryErrors.length > 0 && (
                      <div className="rounded border border-amber-500/30 bg-amber-500/10 p-1.5 text-[10px] text-amber-200">
                        <div className="font-semibold">
                          Transient Gateway Retries ({retryErrors.length}):
                        </div>
                        {retryErrors.map((e, ei) => (
                          <div key={ei} className="font-mono">
                            • {e}
                          </div>
                        ))}
                      </div>
                    )}
                    {ev.result && (
                      <pre className="max-h-40 overflow-auto rounded bg-slate-950/80 p-1.5 text-[10px] text-slate-300">
                        {JSON.stringify(ev.result, null, 2)}
                      </pre>
                    )}
                  </div>
                )}

                {ev.node === "grounding_check" && (
                  <div className="mt-1.5 space-y-1 text-[10px]">
                    <div
                      className={
                        ev.passed ? "text-emerald-300" : "text-rose-300"
                      }
                    >
                      {ev.passed
                        ? ev.corrected
                          ? "Passed after 1 corrective regeneration"
                          : "Passed — all citations & numbers matched evidence"
                        : ev.blocked_fallback
                        ? "Blocked ungrounded reply; returned safe fallback"
                        : "Failed — regenerating once with grounding feedback"}
                    </div>
                    {ev.checked_citations && ev.checked_citations.length > 0 && (
                      <div className="text-slate-400">
                        Citations: {ev.checked_citations.join(", ")}
                      </div>
                    )}
                    {ev.checked_numbers && ev.checked_numbers.length > 0 && (
                      <div className="text-slate-400">
                        Numbers: {ev.checked_numbers.join(", ")}
                      </div>
                    )}
                    {ev.violations && ev.violations.length > 0 && (
                      <div className="rounded bg-rose-500/10 p-1.5 text-rose-200">
                        {ev.violations.map((v, vi) => (
                          <div key={vi}>• {v}</div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
