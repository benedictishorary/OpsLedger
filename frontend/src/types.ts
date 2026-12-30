export interface OrderRow {
  id: string;
  account_id: string;
  account_name: string;
  account_email: string;
  account_tier: "standard" | "pro" | "enterprise";
  account_region: string;
  item_name: string;
  category: string;
  amount_cents: number;
  ordered_at: string;
  delivered_at: string | null;
  status: string;
  is_defective: boolean;
  customer_notes: string;
  shipment_carrier: string | null;
  shipment_tracking: string | null;
  shipment_status: string | null;
  refunded_cents: number;
  badge: "chaos" | "injection" | null;
}

export interface RefundRow {
  id: string;
  order_id: string;
  idempotency_key: string;
  amount_cents: number;
  restocking_fee_cents: number;
  reason: string;
  status: string;
  created_at: string;
}

export interface AuditLogRow {
  id: number;
  order_id: string | null;
  event_type: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface PendingApproval {
  type: string;
  order_id: string;
  item_name: string;
  order_amount_cents: number;
  restocking_fee_pct: number;
  restocking_fee_cents: number;
  refund_amount_cents: number;
  cancel_shipment: boolean;
  idempotency_key: string;
  applied_rules: string[];
  explanation: string;
  chaos_mode: boolean;
}

export interface TraceChunk {
  title: string;
  section: string;
  score: number;
  effective_date: string;
}

export interface TraceEvent {
  node: "retrieve_policy" | "call_model" | "execute_read_tools" | "approval_gate" | "grounding_check" | string;
  elapsed_ms?: number;
  relevant?: boolean;
  chunks?: TraceChunk[];
  tool?: string;
  args?: Record<string, unknown>;
  result?: Record<string, unknown>;
  tool_calls?: Array<{ name: string; args?: Record<string, unknown> }>;
  input_tokens?: number;
  output_tokens?: number;
  total_tokens?: number;
  cost_usd?: number;
  approved?: boolean;
  chaos_mode?: boolean;
  action?: string;
  passed?: boolean;
  corrected?: boolean;
  blocked_fallback?: boolean;
  checked_citations?: string[];
  checked_numbers?: string[];
  violations?: string[];
}

export interface TurnMetrics {
  latency_ms: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  cost_usd: number;
  retries: number;
  grounded: boolean;
  grounding_corrected?: boolean;
  grounding_fallback?: boolean;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  status?: "completed" | "awaiting_approval" | "error";
  trace?: TraceEvent[];
  metrics?: TurnMetrics;
}

export function formatUsd(cents: number): string {
  return `$${(cents / 100).toFixed(2)}`;
}
