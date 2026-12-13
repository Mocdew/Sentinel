// Typed access to the static snapshot exported by scripts/export_snapshot.py.
// The shapes mirror amlengine/dashboard/services.py, so a later API can replace this file.
import raw from "@/data/snapshot.json";

export type Role = "analyst" | "officer" | "auditor" | "data_scientist";

export interface QueueItem {
  item_id: string;
  run_id: string;
  rank: number;
  customer_id: string;
  source: string;
  day: string;
  probability: number;
  above_cutoff: boolean;
  reasons: string[] | null;
  status: string;
  decided_by: string | null;
  /** Masked for roles that don't see personal data; null for roles that don't see customers. */
  customer_name?: string | null;
}

export interface Finding {
  policy_id: string;
  finding_type: string;
  severity: string;
  message: string;
  reasons: string[] | null;
}

export interface Flag {
  flag_id: string;
  source: string;
  model: string;
  score: number;
  date: string;
  reasons: string[] | null;
}

export interface HistoryRow {
  ts: string;
  actor: string;
  action: string;
  note: string;
}

export interface Transaction {
  transaction_id: string;
  timestamp: string;
  type: string;
  direction: "in" | "out";
  amount: number;
  currency: string;
  counterparty_name: string | null;
  counterparty_country: string | null;
  cross_border: boolean;
}

export interface Detail {
  item: QueueItem;
  findings: Finding[];
  flags: Flag[];
  history: HistoryRow[];
  customer: Record<string, string | boolean | null> | null;
  accounts: Record<string, string | null>[];
  transactions: Transaction[];
  alerts: { alert_id: string; created_date: string; scenario: string; decision: string; case_id?: string }[];
  customer_visible: boolean;
}

export interface Proposal {
  id: string;
  /** withdrawn and superseded are set by the watcher itself, never by a person. */
  status: "pending" | "approved" | "rejected" | "withdrawn" | "superseded";
  created_at: string;
  summary: string;
  source: { id: string; title: string; url: string; fetched_at: string; snapshot_sha256: string; fatf: string[] };
  change: { kind: string; key: string; evidence: string };
  target: { type: string; name: string | null; op: string; item: string | null };
  old_value: unknown;
  new_value: unknown;
  affected_policies: string[];
  decision: { by: string | null; on: string | null; note: string | null } | null;
  fixture?: boolean;
}

export interface Run {
  run_id: string;
  generated_at: string;
  as_of: string;
  includes_drafts: boolean;
  profile_version: number;
  has_ml: boolean;
  has_queue: boolean;
  data_current: boolean;
  totals: {
    breaches: number;
    red_flags: number;
    insufficient_evidence: number;
    control_records_checked: number;
    control_records_passed: number;
    control_pass_rate: number;
  };
}

export interface PolicyScore {
  policy: string;
  kind: "control" | "detection";
  fatf: string[];
  applicable: number;
  passed: number;
  failed: number;
  insufficient: number;
  score: number | null;
}

export interface FatfScore {
  recommendation: string;
  applicable: number;
  passed: number;
  policies: string;
  score: number | null;
}

export interface TrendPoint {
  run_id: string;
  generated_at: string;
  as_of: string;
  control_pass_rate: number;
  breaches: number;
  red_flags: number;
  test_run: boolean;
  profile_version: number;
  data_current: boolean;
}

export interface AuditTrail {
  intact: boolean;
  entries: number;
  explanation: string;
  rows: AuditRow[];
  /** Every event name in the log; null when the request was already filtered to one event. */
  events: string[] | null;
}

export interface AuditRow {
  ts: string;
  event: string;
  actor: string;
  details: unknown;
  hash: string;
}

export interface Model {
  kind: string;
  name: string;
  sha256: string;
  approved: boolean;
  problems: string[];
  validation: string;
  checks: { name: string; value: number; rule: string; passed: boolean }[];
  measures: Record<string, number>;
}

export interface Feedback {
  total: number;
  by_decision: Record<string, number>;
  by_analyst: Record<string, number>;
  by_day: Record<string, number>;
  latest: string | null;
}

/** What a drift check or a retrain returns: a verdict and the plain-text report behind it. */
export interface ModelReport {
  text: string;
  status?: string;
  name?: string;
  validation?: string;
  card?: string;
}

export interface Snapshot {
  queue_runs: Run[];
  queue_run_id: string | null;
  queue: QueueItem[];
  details: Record<string, Detail>;
  proposals: Proposal[];
  runs: Run[];
  audit_run_id: string | null;
  by_policy: Record<string, PolicyScore[]>;
  by_fatf: Record<string, FatfScore[]>;
  policy_titles: Record<string, string>;
  trend: TrendPoint[];
  audit: { intact: boolean; entries: number; explanation: string; rows: AuditRow[]; events: string[] | null };
  models: Model[];
  feedback: { total: number; by_decision: Record<string, number>; by_day: Record<string, number>; latest: string | null };
  roles: Record<Role, { title: string; can: string[]; sees_personal_data: boolean }>;
}

export const snapshot = raw as unknown as Snapshot;
