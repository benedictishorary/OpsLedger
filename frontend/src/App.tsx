import { useCallback, useEffect, useRef, useState } from "react";
import {
  Bot,
  MessageSquarePlus,
  RotateCcw,
  Send,
  ShieldCheck,
  User,
  Zap,
} from "lucide-react";
import { ApprovalModal } from "./components/ApprovalModal";
import { ExecutionTrace } from "./components/ExecutionTrace";
import { OrdersTable } from "./components/OrdersTable";
import { PresetButtons, type PresetScenario } from "./components/PresetButtons";
import type {
  AuditLogRow,
  ChatMessage,
  OrderRow,
  PendingApproval,
  RefundRow,
} from "./types";

const API_BASE = (import.meta.env.VITE_API_URL ?? "").replace(/\/+$/, "");

function newThreadId() {
  return `thr-${crypto.randomUUID().slice(0, 8)}`;
}

export default function App() {
  const [threadId, setThreadId] = useState<string>(() => newThreadId());
  const [mobileTab, setMobileTab] = useState<"chat" | "data">("chat");
  const [chaosMode, setChaosMode] = useState<boolean>(false);
  const [llmConfigured, setLlmConfigured] = useState<boolean>(true);
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: "welcome",
      role: "assistant",
      content:
        "Welcome to OpsLedger. Ask a policy question, look up an order, or request a refund. Pick a preset below or toggle Chaos Mode to test transient 503 retries and timeout compensation.",
      status: "completed",
    },
  ]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [approving, setApproving] = useState(false);
  const [pendingApproval, setPendingApproval] =
    useState<PendingApproval | null>(null);

  const [orders, setOrders] = useState<OrderRow[]>([]);
  const [refunds, setRefunds] = useState<RefundRow[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogRow[]>([]);
  const [loadingData, setLoadingData] = useState(false);
  const chatEndRef = useRef<HTMLDivElement>(null);

  const refreshData = useCallback(async () => {
    setLoadingData(true);
    try {
      const [ordersRes, refundsRes, healthRes] = await Promise.all([
        fetch(`${API_BASE}/api/orders`),
        fetch(`${API_BASE}/api/refunds`),
        fetch(`${API_BASE}/api/health`),
      ]);
      if (ordersRes.ok) {
        const data = await ordersRes.json();
        setOrders(data.orders ?? []);
      }
      if (refundsRes.ok) {
        const data = await refundsRes.json();
        setRefunds(data.refunds ?? []);
        setAuditLogs(data.audit_logs ?? []);
      }
      if (healthRes.ok) {
        const h = await healthRes.json();
        setLlmConfigured(Boolean(h.llm_configured));
      }
    } finally {
      setLoadingData(false);
    }
  }, []);

  useEffect(() => {
    void refreshData();
  }, [refreshData]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending]);

  const sendMessage = useCallback(
    async (text: string, overrideChaos?: boolean) => {
      const trimmed = text.trim();
      if (!trimmed || sending) return;
      const effectiveChaos = overrideChaos ?? chaosMode;

      setMessages((prev) => [
        ...prev,
        { id: crypto.randomUUID(), role: "user", content: trimmed },
      ]);
      setInput("");
      setSending(true);

      try {
        const res = await fetch(`${API_BASE}/api/chat`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            thread_id: threadId,
            message: trimmed,
            chaos_mode: effectiveChaos,
          }),
        });
        const data = await res.json();
        if (!res.ok) {
          setMessages((prev) => [
            ...prev,
            {
              id: crypto.randomUUID(),
              role: "assistant",
              content: data.detail || "Request failed.",
              status: "error",
            },
          ]);
        } else {
          setMessages((prev) => [
            ...prev,
            {
              id: crypto.randomUUID(),
              role: "assistant",
              content: data.reply || "",
              status: data.status,
              trace: data.trace,
              metrics: data.metrics,
            },
          ]);
          if (data.status === "awaiting_approval" && data.pending_action) {
            setPendingApproval(data.pending_action);
          }
        }
      } catch (err) {
        setMessages((prev) => [
          ...prev,
          {
            id: crypto.randomUUID(),
            role: "assistant",
            content: `Network error: ${String(err)}`,
            status: "error",
          },
        ]);
      } finally {
        setSending(false);
        void refreshData();
      }
    },
    [chaosMode, refreshData, sending, threadId]
  );

  const handleApproval = async (approved: boolean) => {
    if (approving) return;
    setApproving(true);
    try {
      const res = await fetch(`${API_BASE}/api/approve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          thread_id: threadId,
          approved,
          chaos_mode: chaosMode,
        }),
      });
      const data = await res.json();
      setPendingApproval(null);
      setMessages((prev) => [
        ...prev,
        {
          id: crypto.randomUUID(),
          role: "assistant",
          content: res.ok
            ? data.reply || "Action processed."
            : data.detail || "Approval call failed.",
          status: res.ok ? "completed" : "error",
          trace: res.ok ? data.trace : undefined,
          metrics: res.ok ? data.metrics : undefined,
        },
      ]);
    } catch (err) {
      setPendingApproval(null);
      setMessages((prev) => [
        ...prev,
        {
          id: crypto.randomUUID(),
          role: "assistant",
          content: `Network error during approval: ${String(err)}`,
          status: "error",
        },
      ]);
    } finally {
      setApproving(false);
      void refreshData();
    }
  };

  const handlePreset = (preset: PresetScenario) => {
    if (preset.enableChaos) {
      setChaosMode(true);
    }
    void sendMessage(preset.prompt, preset.enableChaos ?? chaosMode);
  };

  const handleNewThread = () => {
    setThreadId(newThreadId());
    setPendingApproval(null);
    setMessages([
      {
        id: crypto.randomUUID(),
        role: "assistant",
        content: "Started a fresh conversation thread. How can I help?",
        status: "completed",
      },
    ]);
  };

  const handleResetDb = async () => {
    await fetch(`${API_BASE}/api/reset`, { method: "POST" });
    setPendingApproval(null);
    await refreshData();
  };

  return (
    <div className="flex h-dvh flex-col bg-slate-950 text-slate-100">
      <header className="flex flex-wrap items-center justify-between gap-2.5 border-b border-slate-800 bg-slate-900/90 px-3 py-2.5 sm:px-5 sm:py-3">
        <div className="flex items-center gap-2.5">
          <div className="rounded-xl bg-indigo-600/20 p-2 text-indigo-400">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-base font-bold tracking-tight text-white">
              OpsLedger
            </h1>
            <p className="hidden text-[11px] text-slate-400 sm:block">
              Multi-turn support agent • Rules in code • Never refunds twice
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 sm:gap-2.5">
          {!llmConfigured && (
            <span className="rounded-full border border-rose-500/40 bg-rose-500/15 px-3 py-1 text-xs font-medium text-rose-200">
              GEMINI_API_KEY missing in server .env
            </span>
          )}

          <button
            type="button"
            onClick={() => setChaosMode((v) => !v)}
            title="Test orders: ORD-CHAOS-503 (transient 503 retry) and ORD-CHAOS-TIMEOUT (cancel + timeout escalation)"
            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-semibold transition sm:gap-2 sm:px-3.5 ${
              chaosMode
                ? "border-amber-500 bg-amber-500/20 text-amber-200 shadow-sm shadow-amber-500/20"
                : "border-slate-700 bg-slate-800 text-slate-300 hover:bg-slate-700"
            }`}
          >
            <Zap className="h-3.5 w-3.5" />
            Chaos: {chaosMode ? "ON" : "OFF"}
          </button>

          <button
            type="button"
            onClick={handleNewThread}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 sm:px-3"
          >
            <MessageSquarePlus className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">New Thread</span>
            <span className="sm:hidden">New</span>
          </button>

          <button
            type="button"
            onClick={() => void handleResetDb()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 sm:px-3"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Reset Demo DB</span>
            <span className="sm:hidden">Reset</span>
          </button>
        </div>
      </header>

      <div className="flex border-b border-slate-800 bg-slate-900/70 p-2 lg:hidden">
        <div className="grid w-full grid-cols-2 gap-1 rounded-xl bg-slate-950 p-1">
          <button
            type="button"
            onClick={() => setMobileTab("chat")}
            className={`rounded-lg py-1.5 text-xs font-semibold transition ${
              mobileTab === "chat"
                ? "bg-indigo-600 text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Chat
          </button>
          <button
            type="button"
            onClick={() => setMobileTab("data")}
            className={`rounded-lg py-1.5 text-xs font-semibold transition ${
              mobileTab === "data"
                ? "bg-indigo-600 text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Orders &amp; Refunds ({orders.length}/{refunds.length})
          </button>
        </div>
      </div>

      <main className="flex min-h-0 flex-1 flex-col overflow-hidden p-2.5 sm:p-4 lg:grid lg:grid-cols-12 lg:gap-4">
        <section
          className={`min-h-0 flex-1 flex-col gap-2.5 sm:gap-3 lg:col-span-5 ${
            mobileTab === "chat" ? "flex" : "hidden"
          } lg:flex`}
        >
          <PresetButtons disabled={sending || approving} onSelect={handlePreset} />

          <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/70">
            <div className="flex flex-wrap items-center justify-between gap-1 border-b border-slate-800 px-3 py-2 text-[11px] text-slate-400 sm:px-4">
              <span>
                Thread:{" "}
                <code className="text-slate-200">{threadId}</code>
              </span>
              <span className="truncate text-[10px] sm:text-[11px]">
                Chaos: ORD-CHAOS-503 • ORD-CHAOS-TIMEOUT
              </span>
            </div>

            <div className="flex-1 space-y-3 overflow-y-auto p-3 sm:p-4">
              {messages.map((msg) => (
                <div
                  key={msg.id}
                  className={`flex gap-2.5 ${
                    msg.role === "user" ? "justify-end" : "justify-start"
                  }`}
                >
                  {msg.role === "assistant" && (
                    <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-indigo-600/20 text-indigo-300">
                      <Bot className="h-4 w-4" />
                    </div>
                  )}
                  <div
                    className={`max-w-[90%] rounded-2xl px-3.5 py-2.5 text-sm leading-relaxed ${
                      msg.role === "user"
                        ? "whitespace-pre-wrap bg-indigo-600 text-white"
                        : msg.status === "error"
                        ? "border border-rose-500/40 bg-rose-500/10 text-rose-100"
                        : "border border-slate-800 bg-slate-950 text-slate-100"
                    }`}
                  >
                    <div className="whitespace-pre-wrap">{msg.content}</div>
                    {msg.role === "assistant" && (
                      <ExecutionTrace trace={msg.trace} metrics={msg.metrics} />
                    )}
                  </div>
                  {msg.role === "user" && (
                    <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-slate-800 text-slate-300">
                      <User className="h-4 w-4" />
                    </div>
                  )}
                </div>
              ))}
              {sending && (
                <div className="flex items-center gap-2 text-xs text-slate-400">
                  <Bot className="h-4 w-4 animate-pulse text-indigo-400" />
                  Checking policy and backend rules...
                </div>
              )}
              <div ref={chatEndRef} />
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                void sendMessage(input);
              }}
              className="flex items-center gap-2 border-t border-slate-800 p-2.5 sm:p-3"
            >
              <input
                type="text"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                disabled={sending || Boolean(pendingApproval)}
                placeholder="Ask about a policy, order ID (e.g. ORD-1004)..."
                className="min-w-0 flex-1 rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-base text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none disabled:opacity-50 sm:px-3.5 sm:text-sm"
              />
              <button
                type="submit"
                disabled={sending || !input.trim() || Boolean(pendingApproval)}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-sm font-semibold text-white transition hover:bg-indigo-500 disabled:opacity-50 sm:px-4"
              >
                <Send className="h-4 w-4" />
                <span className="hidden sm:inline">Send</span>
              </button>
            </form>
          </div>
        </section>

        <section
          className={`min-h-0 flex-1 flex-col lg:col-span-7 ${
            mobileTab === "data" ? "flex" : "hidden"
          } lg:flex`}
        >
          <OrdersTable
            orders={orders}
            refunds={refunds}
            auditLogs={auditLogs}
            loading={loadingData}
          />
        </section>
      </main>

      {pendingApproval && (
        <ApprovalModal
          action={pendingApproval}
          submitting={approving}
          onConfirm={() => void handleApproval(true)}
          onReject={() => void handleApproval(false)}
        />
      )}
    </div>
  );
}
