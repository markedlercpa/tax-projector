export type Me = {
  oid: string;
  email: string;
  name: string;
  roles: string[];
  permissions: string[];
};
export type Tenant = {
  id: string;
  name: string;
  ignition_link: string;
  status: string;
  created_at: string;
};
export type Workspace = Tenant & {
  plan_role: string | null;
  can: Record<string, boolean>;
};
export type Member = {
  id: string;
  email: string;
  display_name: string;
  plan_role: string;
  linked: boolean;
};
export type Entity = {
  id: string;
  legal_name: string;
  return_form: string;
  fye_month: number;
  books_source: string;
  ein_on_file: boolean;
  qbo_status: string;
};
export type Taxpayer = {
  id: string;
  display_name: string;
  type: string;
  filing_status: string;
};
export type Plan = {
  id: string;
  tax_year: number;
  status: string;
  ytd_period_end: string;
  basis: string;
};
export type Connection = {
  id: string;
  entity_id: string;
  entity_name: string;
  realm_id: string;
  company_name: string;
  status: string;
  connected_by: string;
  connected_on: string;
  last_sync_at: string | null;
  last_refresh_at: string | null;
  last_error: string;
};
export type Check = {
  label: string;
  as_of: string;
  debits: string;
  credits: string;
  difference: string;
  balanced: boolean;
  lines: number;
};
export type Batch = {
  id: string;
  entity_id: string;
  source: string;
  status: string;
  row_count: number;
  as_of_py_fye: string;
  as_of_py_ytd: string;
  as_of_cy_ytd: string;
  error: string;
  created_at: string;
  committed_at: string | null;
  checks?: Check[];
  unmapped_count?: number;
};
export type Account = {
  id: string;
  source_account_id: string;
  name: string;
  acct_type: string;
  active: boolean;
  tax_category_code: string | null;
  suggested_category_code: string | null;
};
export type Category = {
  code: string;
  name: string;
  pl_section: string;
  m1_rule: string;
};
export type TraceLine = {
  key: string;
  label: string;
  value: string;
  rule: string;
  authority: string;
  inputs: Record<string, string>;
};
export type Adjustment = {
  id: string;
  target_kind: string;
  entity_id: string | null;
  tax_category_code: string | null;
  taxpayer_id: string | null;
  amount: string;
  reason: string;
  category: string;
  source_note: string;
  created_by: string;
};
export type GridRow = {
  tax_category_code: string;
  name: string;
  pl_section: string;
  py_actual: string;
  py_ytd: string;
  cy_ytd: string;
  method: string;
  method_label: string;
  fixed_monthly: string | null;
  remaining: string;
  override: string;
  overridden: boolean;
  adjustments: Adjustment[];
  fy_projection: string;
  flags: string[];
  trace: TraceLine[];
};
export type Grid = {
  entity_name: string;
  batch_id: string | null;
  months_covered: number;
  rows: GridRow[];
  totals: Record<string, string>;
  rates_verified: boolean;
};
export type EntityResult = {
  entity_id: string;
  name: string;
  return_form: string;
  book_income: string;
  meals_nondeductible: string;
  entertainment_nondeductible: string;
  ordinary_business_income?: string;
  guaranteed_payments?: string;
  taxable_income?: string;
  income_tax?: string;
  k1s: {
    owner_id: string;
    owner_name: string;
    profit_pct: string;
    ordinary_income: string;
    guaranteed_payments?: string;
    se_earnings?: string;
  }[];
  trace: TraceLine[];
  flags: string[];
};
export type TaxpayerResult = {
  taxpayer_id: string;
  name: string;
  filing_status: string;
  w2_wages: string;
  k1_income: string;
  guaranteed_payments?: string;
  se_tax?: string;
  se_tax_deduction?: string;
  agi: string;
  standard_deduction: string;
  qbi_deduction: string;
  taxable_income: string;
  income_tax: string;
  total_federal_tax: string;
  trace: TraceLine[];
  flags: string[];
  checks: string[];
};
export type CalcRun = {
  id: string;
  snapshot_hash: string;
  created_at: string;
  rates_verified: boolean;
  results: {
    entities: EntityResult[];
    taxpayers: TaxpayerResult[];
    projected_federal_tax: string;
    individual_federal_tax?: string;
    corporate_federal_tax?: string;
    rates_verified: boolean;
  };
};
export type Deliverable = {
  id: string;
  version: number;
  status: string;
  is_draft: boolean;
  error: string;
  created_at: string;
};
export type Ownership = {
  id: string;
  owner_taxpayer_id: string;
  owned_entity_id: string;
  profit_pct: string;
};
export type StepKey =
  | "setup"
  | "books"
  | "mapping"
  | "projections"
  | "results"
  | "deliverable";
export type StepState =
  | "not_started"
  | "in_progress"
  | "attention"
  | "complete"
  | "locked";
export type Step = {
  key: StepKey;
  label: string;
  state: StepState;
  summary: string;
  blockers: string[];
};
export type StatusEntity = {
  id: string;
  name: string;
  return_form: string;
  books_source: string;
  periods: { py_fye: string; py_ytd: string; cy_ytd: string } | null;
  outdated_batches: number;
  ownership_pct: string;
  qbo_status: string;
  latest_batch: {
    id: string;
    status: string;
    source: string;
    error: string;
    created_at: string;
    checks: Check[];
    balanced: boolean;
    unmapped: number;
  } | null;
  committed_batch_id: string | null;
};
export type PlanStatus = {
  plan_id: string;
  current_step: StepKey;
  steps: Step[];
  entities: StatusEntity[];
  calculation_current: boolean;
  rates_verified: boolean;
};
