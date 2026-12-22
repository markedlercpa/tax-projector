/** Types and helpers for the accounting and finance section. Money arrives as strings. */

export type FinPeriodRow = {
  period_end: string;
  source: string;
  row_count: number;
  loaded_at: string;
};
export type CloseSummary = {
  id: string;
  entity_id: string;
  period_end: string;
  status: "open" | "closed";
  closed_by: string;
  closed_at: string | null;
  counts: { total: number; done: number; prepared: number };
};
export type FinOverview = {
  entity: { id: string; name: string; fye_month: number; books_source: string };
  qbo_connected: boolean;
  periods: FinPeriodRow[];
  books: {
    basis?: string;
    last_pull?: { at: string; status: string; error: string };
    commentary?: Record<string, string>;
  };
  closes: CloseSummary[];
  can_edit: boolean;
  can_close: boolean;
};
export type Check = { status: "pass" | "fail" | "na"; detail: string };
export type CloseTask = {
  id: string;
  position: number;
  section: string;
  title: string;
  description: string;
  due_day: number;
  due_date: string;
  assignee: string;
  reviewer: string;
  check_key: string;
  check: Check | null;
  status: "open" | "in_progress" | "prepared" | "reviewed" | "na";
  prepared_by: string;
  prepared_at: string | null;
  reviewed_by: string;
  reviewed_at: string | null;
  notes: string;
};
export type CloseDetail = CloseSummary & {
  checks: Record<string, Check>;
  tasks: CloseTask[];
  overdue: number;
};

export type Line = { account_id: string; name: string; amount: string };
export type PeriodOut = {
  period_end: string;
  pl: Record<string, string>;
  bs: Record<string, string>;
  pl_lines: Record<string, Line[]>;
  bs_lines: Record<string, Line[]>;
  ytd_income: string;
  summary: Record<string, string>;
  out_of_balance: string;
  flags: string[];
};
export type CashFlowOut = {
  period_end: string;
  net_income: string;
  depreciation: string;
  working_capital: Record<string, string>;
  operating: string;
  investing: string;
  financing_debt: string;
  financing_equity: string;
  net_change: string;
  beginning_cash: string;
  ending_cash: string;
};
export type Statements = {
  groups?: Record<string, { label: string; statement: "pl" | "bs" }>;
  periods: PeriodOut[];
  cash_flows: CashFlowOut[];
  flags: string[];
};
export type FinAccountRow = {
  id: string;
  name: string;
  acct_type: string;
  fin_group: string | null;
  default_group: string | null;
  group: string | null;
};

export type Metric = {
  key: string;
  label: string;
  unit: string;
  direction: number;
  definition: string;
};
export type ScoreCell = {
  period_end: string;
  value: string | null;
  status: "on" | "off" | "none";
};
export type ScoreRow = {
  id: string;
  entity_id: string | null;
  title: string;
  owner: string;
  source: "auto" | "manual";
  metric_key: string;
  unit: string;
  goal: string | null;
  op: ">=" | "<=" | "=";
  grain: "weekly" | "monthly";
  position: number;
  active: boolean;
  cells: ScoreCell[];
  on_track_pct: number | null;
};
export type Scorecard = { grain: string; columns: string[]; rows: ScoreRow[] };

export type CashCategory = {
  category: string;
  section: string;
  weeks: string[];
  total: string;
  items: {
    name: string;
    src: string;
    refs: string[];
    weeks: string[];
    total: string;
  }[];
};
export type Forecast = {
  as_of: string;
  week_ends: string[];
  beginning: string[];
  receipts: string[];
  disbursements: string[];
  financing: string[];
  ending: string[];
  loc_balance: string[];
  loc_available: string[];
  categories: CashCategory[];
  excluded: { src: string; name: string; amount: string; reason: string }[];
  summary: {
    beginning_cash: string;
    week13_end: string;
    low: string;
    low_week: number;
    low_date: string;
    first_breach_week: number | null;
    total_receipts: string;
    total_disbursements: string;
    min_cash: string;
    held_back_ar: string;
  };
  flags: string[];
};
export type CashItem = Record<string, string | boolean>;
export type CashLine = {
  id: string;
  category: string;
  label?: string;
  amount: string;
  cap?: string;
  active?: boolean;
  section?: string;
  end?: string;
  sched: Record<string, unknown> & { type: string };
};
export type CashModel = {
  settings: Record<string, string>;
  rules?: unknown;
  lines: CashLine[];
  overrides: unknown[];
  not_in_forecast?: string[];
  log?: { at: string; by: string; text: string }[];
};
export type Cash13 = {
  model: CashModel;
  sources: {
    as_of: string | null;
    source: string;
    counts: Record<string, number>;
    totals: Record<string, string>;
    items: { ar: CashItem[]; ap: CashItem[]; billings: CashItem[] };
  };
  forecast: Forecast | null;
  error: string;
  note: string;
};

export type QofeMonth = {
  period_end: string;
  revenue: string;
  reported_ebitda: string;
  adjustments: Record<string, string>;
  total_adjustments: string;
  adjusted_ebitda: string;
  nwc: string;
  ttm_revenue: string | null;
  ttm_reported_ebitda: string | null;
  ttm_adjusted_ebitda: string | null;
};
export type Adjustment = {
  id: string;
  period_end: string;
  category: string;
  label: string;
  amount: string;
  support: string;
};
export type ValuationOut = {
  ebitda_basis: string;
  cases: Record<
    string,
    { multiple: string; enterprise_value: string; equity_value: string }
  >;
  debt: string;
  cash: string;
  nwc_adjustment: string;
  transaction_costs: string;
  cash_free_debt_free: boolean;
  notes: string[];
};
export type DscrOut = Record<string, string | boolean | null | string[]> & {
  dscr: string | null;
  meets_threshold: boolean | null;
  notes: string[];
};
export type QofeView = {
  adjustments: Adjustment[];
  categories: Record<string, string>;
  valuation_inputs: Record<string, string | boolean>;
  dscr_inputs: Record<string, string>;
  note: string;
  as_of?: string;
  result: {
    as_of: string;
    months: QofeMonth[];
    ttm_revenue: string | null;
    ttm_reported_ebitda: string | null;
    ttm_adjusted_ebitda: string | null;
    ttm_by_category: Record<string, string>;
    nwc_peg: string | null;
    nwc_actual: string | null;
    flags: string[];
  } | null;
  ebitda_basis?: string;
  valuation: ValuationOut | null;
  dscr: DscrOut | null;
};

export const GROUP_LABELS: Record<string, string> = {
  revenue: "Revenue",
  cogs: "Cost of revenue",
  opex: "Operating expenses",
  depreciation: "Depreciation and amortization",
  other_income: "Other income",
  other_expense: "Other expense",
  interest: "Interest expense",
  income_tax: "Income taxes",
  cash: "Cash",
  ar: "Accounts receivable",
  inventory: "Inventory and WIP",
  other_current_assets: "Other current assets",
  fixed_assets: "Fixed assets, net",
  other_assets: "Other assets",
  ap: "Accounts payable",
  credit_cards: "Credit cards",
  accrued_liabilities: "Accrued and other current liabilities",
  deferred_revenue: "Deferred revenue",
  current_debt: "Lines of credit and current debt",
  long_term_debt: "Long-term debt",
  equity: "Equity",
};

/** Format a metric value for its unit. */
export function fmtUnit(v: string | null | undefined, unit: string): string {
  if (v === null || v === undefined || v === "") return "";
  const n = Number(v);
  if (Number.isNaN(n)) return String(v);
  if (unit === "usd") {
    const s = Math.abs(n).toLocaleString("en-US", { maximumFractionDigits: 0 });
    return n < 0 ? `($${s})` : `$${s}`;
  }
  if (unit === "pct")
    return `${n.toLocaleString("en-US", { maximumFractionDigits: 1 })}%`;
  if (unit === "ratio")
    return `${n.toLocaleString("en-US", { maximumFractionDigits: 2 })}x`;
  return n.toLocaleString("en-US", { maximumFractionDigits: 1 });
}

export function monthLabel(iso: string): string {
  const [y = 0, m = 1] = iso.split("-").map(Number);
  return new Date(y, m - 1, 1).toLocaleDateString("en-US", {
    month: "short",
    year: "numeric",
  });
}

export function shortDate(iso: string): string {
  const [y = 0, m = 1, d = 1] = iso.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("en-US", {
    month: "numeric",
    day: "numeric",
  });
}

/** Last day of the month before today, as YYYY-MM-DD. */
export function lastMonthEnd(): string {
  const d = new Date();
  const end = new Date(d.getFullYear(), d.getMonth(), 0);
  return isoDate(end);
}

export function isoDate(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function monthEndOf(iso: string): string {
  const [y = 0, m = 1] = iso.split("-").map(Number);
  return isoDate(new Date(y, m, 0));
}
