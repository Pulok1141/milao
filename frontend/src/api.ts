import { lang, t } from "./i18n/index.ts";

export type Role = "viewer" | "analyst" | "approver" | "owner";

export interface Person {
  email: string;
  name: string;
  role: Role;
}

export interface User extends Person {
  must_change: boolean;
  two_step: boolean;
  recovery_left: number;
}

export interface Setup {
  demo: boolean;
  public_demo: boolean;
  demo_accounts: Person[];
  demo_password: string;
  providers: Record<string, string>;
  kinds: Kind[];
  actions: Record<Kind, Action[]>;
  approval_limit: number;
  roles: Role[];
  ai: boolean;
}

export type Kind =
  | "needs_review"
  | "paid_not_recorded"
  | "claimed_no_payment"
  | "trx_reused"
  | "duplicate_charge"
  | "amount_mismatch"
  | "fee_overcharge"
  | "not_settled"
  | "payout_mismatch"
  | "refund_missing"
  | "orphan_payment";

export type Action =
  | "match"
  | "none_of_these"
  | "release_order"
  | "hold_order"
  | "refund_customer"
  | "accept_difference"
  | "settle_with_customer"
  | "claim_from_provider"
  | "dismiss";

export type Status = "open" | "pending" | "resolved" | "cleared" | "recovered";

export interface Run {
  id: number;
  as_of: string;
  started_by: string;
  seconds: number;
  orders: number;
  payments: number;
  new_matches: number;
  opened: number;
  cleared: number;
}

export interface Summary {
  kinds: Partial<Record<Kind, { count: number; amount: number }>>;
  pending: number;
  providers: { code: string; name: string; owed: number; claimed: number }[];
  banked: number;
  sales: number;
  unexplained: number;
  matches: { reference?: number; scored?: number; human?: number };
  payments: number;
  last_run: Run | null;
}

export interface Insights {
  daily: { day: string; amount: number; payments: number; odd: "" | "high" | "low" }[];
  expected: {
    days: { day: string; providers: Record<string, number> }[];
    late: Record<string, number>;
    later: Record<string, number>;
    total: number;
  };
}

export interface OrderSlip {
  ref: string;
  amount: number;
  status: "paid" | "unpaid";
  channel: "checkout" | "manual";
  phone: string;
  same_phone: boolean;
  claimed_trx: string;
  at: string;
}

export interface PaymentSlip {
  trx_id: string;
  amount: number;
  phone: string;
  same_phone: boolean;
  order_ref: string;
  at: string;
  probability?: number;
  /** How much each clue counts for (+) or against (-) this payment. */
  why?: Record<string, number>;
}

export interface Evidence {
  order?: OrderSlip;
  other_order?: OrderSlip;
  payment?: PaymentSlip;
  second_payment?: PaymentSlip;
  candidates?: PaymentSlip[];
  other_candidates?: number;
  difference?: number;
  refund_promised?: number;
  refund_sent?: number;
  due_on?: string;
  days_late?: number;
  settled?: number;
  settlement?: {
    batch: string;
    payments: number;
    gross: number;
    fee: number;
    net: number;
    settled_on: string;
  };
  agreed_fee_bps?: number;
  agreed_fee?: number;
  overcharged_payments?: number;
  examples?: { trx_id: string; gross: number; fee: number; agreed_fee: number }[];
  deposit?: { amount: number; deposited_on: string | null };
}

export interface CaseRow {
  id: number;
  kind: Kind;
  subject: string;
  provider: string;
  amount: number;
  status: Status;
  opened_at: string;
  action: Action | "";
}

export interface CaseFull extends CaseRow {
  evidence: Evidence;
  action_trx: string;
  note: string;
  proposed_by: string;
  decided_by: string;
  closed_at: string | null;
  message: { to: { en: string; bn: string }; en: string; bn: string };
}

export interface CaseList {
  total: number;
  amount: number;
  page_size: number;
  cases: CaseRow[];
}

export interface Books {
  balances: Record<string, number>;
  entries: {
    seq: number;
    at: string;
    memo: string;
    lines: Record<string, number>;
    posted_by: string;
    hash: string;
  }[];
}

export interface Verification {
  ok: boolean;
  entries: number;
  latest_hash?: string;
  broken_at?: number;
  problem?: string;
}

export type HistoryAction =
  | "signed_in"
  | "signed_out"
  | "sign_in_blocked"
  | "password_changed"
  | "two_step_on"
  | "two_step_off"
  | "recovery_used"
  | "device_signed_out"
  | "person_added"
  | "role_changed"
  | "person_stopped"
  | "person_restored"
  | "password_reset"
  | "reconciled"
  | "imported"
  | "decided"
  | "proposed"
  | "approved"
  | "sent_back"
  | "phone_seen"
  | "exported"
  | "customer_found"
  | "customer_forgotten"
  | "demo_restarted";

export interface HistoryRow {
  seq: number;
  at: string;
  who: string;
  action: HistoryAction;
  subject: string;
  detail: Record<string, string | number>;
}

export interface HistoryList {
  everyone: boolean;
  actions: HistoryAction[];
  rows: HistoryRow[];
}

export interface Report {
  month: string;
  made_at: string;
  providers: Record<
    string,
    { name: string; received: number; payments: number; refunded: number; fee: number; paid_out: number }
  >;
  problems: Partial<Record<Kind, { found: number; amount: number; open: number; open_amount: number }>>;
  balances: Record<string, number>;
  books: Verification;
  history: Verification;
}

export interface Device {
  id: string;
  device: string;
  created_at: string;
  seen_at: string;
  here: boolean;
}

export interface Colleague extends Person {
  id: number;
  active: boolean;
  two_step: boolean;
  seen_at: string | null;
}

export interface Found {
  orders: { ref: string; amount: number; at: string }[];
  payments: { ref: string; amount: number; at: string }[];
  cases: number[];
}

export interface Answer {
  topic: string;
  text: string;
  rows: { name: string; amount: number | null; count: number | null; href: string }[];
  href: string;
  by: "milao" | "claude";
}

export interface Scenario {
  hand_typed_payments: number;
  sent_to_a_person: number;
  methods: {
    method: string;
    matched_correctly: number;
    wrong_share: number;
    wrong_matches: number;
    wrong_paisa: number;
  }[];
  faults: Partial<
    Record<Kind, { planted: number; found: number; referred: number; false: number }>
  >;
  curve: { threshold: number; automatic: number; wrong_share: number }[];
}

export interface Accuracy {
  shops: number;
  orders_per_shop: number;
  target_error: number;
  threshold: number;
  normal: Scenario;
  live_sale: Scenario;
  messy: Scenario;
  speed: { orders: number; seconds: number }[];
}

export class ApiError extends Error {
  readonly status: number;
  readonly rows: string[];
  readonly code: string;

  constructor(status: number, message: string, rows: string[] = [], code = "") {
    super(message);
    this.status = status;
    this.rows = rows;
    this.code = code;
  }
}

/** Called when the server says nobody is signed in any more. */
let onSignedOut = () => {};
export function whenSignedOut(callback: () => void): void {
  onSignedOut = callback;
}

async function request(path: string, init: RequestInit = {}): Promise<Response> {
  let reply: Response;
  try {
    reply = await fetch(`/api${path}`, {
      ...init,
      // The session is in a cookie that scripts can't read. This header proves the request
      // came from this page, because other sites are not allowed to add it.
      headers: { ...init.headers, "X-Milao": "1", "X-Milao-Lang": lang },
    });
  } catch {
    throw new ApiError(0, t.common.unreachable);
  }
  if (reply.ok) return reply;
  const body = await reply.json().catch(() => ({}));
  if (reply.status === 401 && path !== "/sign-in" && path !== "/me") onSignedOut();
  const detail = typeof body.detail === "string" ? body.detail : t.common.badRequest;
  throw new ApiError(reply.status, reply.status >= 500 ? t.common.serverError : detail, body.rows, body.code);
}

export const get = async <T>(path: string): Promise<T> => (await request(path)).json();

async function send<T>(method: string, path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method };
  if (body !== undefined) {
    init.body = JSON.stringify(body);
    init.headers = { "Content-Type": "application/json" };
  }
  return (await request(path, init)).json();
}

export const post = <T>(path: string, body?: unknown) => send<T>("POST", path, body);
export const patch = <T>(path: string, body: unknown) => send<T>("PATCH", path, body);
export const remove = <T>(path: string) => send<T>("DELETE", path);

export async function upload<T>(path: string, file: File): Promise<T> {
  const form = new FormData();
  form.append("file", file);
  return (await request(path, { method: "POST", body: form })).json();
}

export async function download(path: string, name: string): Promise<void> {
  const url = URL.createObjectURL(await (await request(path)).blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
