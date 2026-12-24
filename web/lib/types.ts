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
  sharepoint_folder: string;
  status: string;
  kind: "family" | "company" | "deal";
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
  state: string;
  sstb: boolean;
  ptet_elected: boolean;
  diagram_x: number | null;
  diagram_y: number | null;
};
export type Taxpayer = {
  id: string;
  display_name: string;
  type: string;
  filing_status: string;
  state: string;
  diagram_x: number | null;
  diagram_y: number | null;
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
  source_plan?: {
    plan_id: string;
    tenant_id: string;
    ytd_period_end: string;
  } | null;
  batch_id: string | null;
  months_covered: number;
  rows: GridRow[];
  totals: Record<string, string>;
  rates_verified: boolean;
};
export type K1 = {
  owner_id: string;
  owner_kind: string;
  owner_name: string;
  profit_pct: string;
  ordinary_income: string;
  guaranteed_payments: string;
  se_earnings: string;
  interest: string;
  ordinary_dividends: string;
  qualified_dividends: string;
  st_capital_gain: string;
  lt_capital_gain: string;
  rental_income: string;
  charitable: string;
  rd_credit: string;
};
export type EntityResult = {
  entity_id: string;
  name: string;
  return_form: string;
  state: string;
  book_income: string;
  meals_nondeductible: string;
  entertainment_nondeductible: string;
  guaranteed_payments: string;
  ordinary_business_income: string;
  separately_stated: Record<string, string>;
  federal_tax: string;
  state_tax: string;
  state_tax_kind: string;
  qbi_w2_wages: string;
  rd_credit: string;
  k1s: K1[];
  trace: TraceLine[];
  flags: string[];
};
export type StateReturn = {
  state: string;
  taxable_income: string;
  state_tax: string;
  local_tax: string;
  ptet_credit: string;
  total_tax: string;
  balance_due: string;
  trace: TraceLine[];
  flags: string[];
};
export type Estimate = {
  quarter: string;
  due_date: string;
  required: string;
  cumulative_required: string;
};
/** Every Form 1040 line is a decimal string keyed by name (see the engine). */
export type TaxpayerResult = Record<string, unknown> & {
  taxpayer_id: string;
  name: string;
  filing_status: string;
  state: string;
  marginal_rate: string;
  state_return: StateReturn | null;
  estimates: Estimate[];
  qbi_components: Record<string, string>[];
  trace: TraceLine[];
  flags: string[];
  checks: string[];
};
export type CalcResults = {
  entities: EntityResult[];
  taxpayers: TaxpayerResult[];
  individual_federal_tax: string;
  individual_state_tax: string;
  corporate_federal_tax: string;
  entity_state_tax: string;
  projected_federal_tax: string;
  projected_total_tax: string;
  structure: { order: string[]; folded: string[]; warnings: string[] };
  rates_verified: boolean;
  basis?: BasisRow[];
};
export type CalcRun = {
  id: string;
  snapshot_hash: string;
  created_at: string;
  rates_verified: boolean;
  results: CalcResults;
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
  owner_kind: "taxpayer" | "entity" | "outside";
  owner_id: string;
  owner_taxpayer_id: string | null;
  owner_entity_id: string | null;
  owner_outside_id: string | null;
  owned_entity_id: string;
  profit_pct: string;
  material_participation: boolean;
  limited_partner: boolean;
};
export type OutsideType =
  | "corporation"
  | "individual"
  | "partnership"
  | "trust"
  | "tax_exempt"
  | "foreign"
  | "other";
export type OutsideOwner = {
  id: string;
  name: string;
  owner_type: OutsideType;
  note: string;
  diagram_x: number | null;
  diagram_y: number | null;
};
export type StructureIssue = {
  entity_id: string;
  level: "error" | "warning";
  message: string;
};
export type Structure = {
  entities: Entity[];
  taxpayers: Taxpayer[];
  ownership: Ownership[];
  outside_owners: OutsideOwner[];
  issues: StructureIssue[];
};
export type InputDef = {
  scope: "taxpayer" | "entity" | "owner";
  key: string;
  label: string;
  kind: "money" | "flag" | "count" | "percent";
  help: string;
  forms: string[];
  group: string;
};
export type InputValue = {
  id: string;
  scope: "taxpayer" | "entity" | "owner";
  taxpayer_id: string | null;
  entity_id: string | null;
  key: string;
  amount: string;
  note: string;
};
export type PlanInputs = {
  catalog: { taxpayer: InputDef[]; entity: InputDef[]; owner: InputDef[] };
  values: InputValue[];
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
  company_plan?: {
    tenant_id: string;
    plan_id: string;
    ytd_period_end: string;
  } | null;
};
export type PlanStatus = {
  plan_id: string;
  current_step: StepKey;
  steps: Step[];
  entities: StatusEntity[];
  calculation_current: boolean;
  rates_verified: boolean;
};

export type AssistantChange = {
  label: string;
  before: string | null;
  after: string | null;
};

export type AssistantProposal = {
  id: string;
  number: number;
  kind: string;
  summary: string;
  changes: AssistantChange[];
  status: "pending" | "applied" | "rejected" | "failed";
  error: string;
  decided_at: string | null;
};

export type AssistantFileRef = {
  id: string;
  name: string;
  size: number;
  kind?: string;
};

export type AssistantItem =
  | { role: "user" | "assistant"; type: "text"; text: string }
  | { role: "user"; type: "files"; files: AssistantFileRef[] }
  | ({ role: "assistant"; type: "proposal" } & AssistantProposal);

export type AssistantThread = {
  configured: boolean;
  can_edit: boolean;
  model_note: string;
  status: "idle" | "running" | "error";
  activity: string;
  error: string;
  messages: AssistantItem[];
  pending_files: AssistantFileRef[];
};

/* ---------- Fixed assets, basis and the multi-year projector ---------- */
export type AssetClass = {
  key: string;
  label: string;
  recovery_years: string;
  method: string;
  convention: string;
  property_type: string;
  bonus_eligible: boolean;
  sec179_eligible: boolean;
  authority: string;
  verified: boolean;
};
export type FixedAsset = {
  id: string;
  entity_id: string;
  description: string;
  class_key: string;
  cost: string;
  placed_in_service: string;
  sec179: string;
  bonus_pct: string | null;
  bonus_elect_out: boolean;
  disposed_on: string | null;
  sale_price: string;
  note: string;
  book_method: "tax" | "sl" | "none";
  book_life_months: number | null;
};
export type AssetYearRow = {
  asset_id: string;
  description: string;
  class_key: string;
  cost: string;
  convention: string;
  beginning_basis: string;
  sec179: string;
  bonus: string;
  depreciation: string;
  total_deduction: string;
  accumulated: string;
  ending_basis: string;
  disposed: boolean;
  amount_realized: string;
  gain: string;
  recapture_1245: string;
  sec1231: string;
  unrecaptured_1250: string;
};
export type DepreciationYear = {
  tax_year: number;
  rows: AssetYearRow[];
  sec179: string;
  bonus: string;
  regular: string;
  total: string;
  ordinary_gain: string;
  sec1231_gain: string;
  unrecaptured_1250: string;
  trace: TraceLine[];
  flags: string[];
};
export type FixedAssetSchedules = {
  years: number[];
  entities: {
    entity_id: string;
    name: string;
    return_form: string;
    assets: FixedAsset[];
    years: Record<string, DepreciationYear>;
  }[];
  notes: string[];
};
export type BasisRow = {
  taxpayer_id: string;
  taxpayer_name: string;
  entity_id: string;
  entity_name: string;
  return_form: string;
  beginning_stock: string;
  beginning_debt: string;
  contributions: string;
  liabilities_change: string;
  income_increases: string;
  distributions: string;
  distribution_gain: string;
  nondeductible: string;
  losses_current: string;
  prior_suspended: string;
  loss_allowed_stock: string;
  loss_allowed_debt: string;
  loss_suspended: string;
  loans_made: string;
  loan_repayments: string;
  ending_stock: string;
  ending_debt: string;
  loss_limit: string;
  flags: string[];
};
export type GrowthRow = {
  revenue_pct: string;
  expense_pct: string;
  wage_pct: string;
};
export type ExitSettings = {
  enabled: boolean;
  year: number;
  entity_id: string;
  kind: "asset" | "stock";
  price: string;
  selling_costs: string;
  equipment_value: string | null;
  real_property_value: string | null;
  other_asset_basis: string;
  apply_qsbs: boolean;
};
export type MultiYearSettings = {
  years: number;
  growth: GrowthRow[];
  entity_growth: { entity_id: string; years: GrowthRow[] }[];
  rate_index_pct: string;
  exit: ExitSettings | null;
};
export type YearSummary = {
  tax_year: number;
  individual_federal_tax: string;
  individual_state_tax: string;
  corporate_federal_tax: string;
  entity_state_tax: string;
  total_tax: string;
  entities: {
    entity_id: string;
    name: string;
    return_form: string;
    book_income: string;
    ordinary_business_income: string;
    federal_tax: string;
    state_tax: string;
    depreciation: string | null;
  }[];
  taxpayers: {
    taxpayer_id: string;
    agi: string;
    total_federal_tax: string;
    state_tax: string;
    total_tax: string;
  }[];
  basis: {
    taxpayer_id: string;
    entity_id: string;
    entity_name: string;
    ending_stock: string;
    ending_debt: string;
    loss_suspended: string;
    distribution_gain: string;
  }[];
  flags: string[];
};
export type ExitOwnerResult = {
  taxpayer_id: string;
  name: string;
  pct: string;
  proceeds: string;
  basis: string;
  ordinary_gain: string;
  capital_gain: string;
  qsbs_excluded: string;
  niit_excluded: string;
  tax_on_exit: string;
  after_tax: string;
};
export type ExitResultOut = {
  year: number;
  entity_id: string;
  entity_name: string;
  return_form: string;
  kind: string;
  price: string;
  selling_costs: string;
  recapture_1245: string;
  sec1231_gain: string;
  goodwill_gain: string;
  unrecaptured_1250: string;
  corporate_tax: string;
  owners: ExitOwnerResult[];
  outside_pct: string;
  tax_on_exit: string;
  lines: { label: string; value: string }[];
  flags: string[];
};
export type MultiYearResultOut = {
  years: YearSummary[];
  baseline: YearSummary[];
  total_tax: string;
  baseline_total_tax: string;
  exit: ExitResultOut | null;
  notes: string[];
  names: Record<string, string>;
  rates_verified: boolean;
  computed_at: string;
};
export type MultiYearOut = {
  plan_id: string;
  settings: MultiYearSettings;
  result: MultiYearResultOut | null;
  computed_at: string | null;
  snapshot_hash: string;
};

export type RecordKind = "family" | "company" | "deal";
export type HomeFamily = {
  id: string;
  name: string;
  kind: "family";
  status: string;
  created_at: string;
  companies: string[];
};
export type HomeCompany = {
  id: string;
  name: string;
  kind: "company";
  status: string;
  created_at: string;
  families: { id: string; name: string; pct: string | null }[];
  deal_only: boolean;
};
export type HomeDeal = {
  id: string;
  name: string;
  kind: "deal";
  status: string;
  created_at: string;
  side?: "buy" | "sell";
  stage?: string;
  deal_status?: string;
};
export type HomeData = {
  families: HomeFamily[];
  companies: HomeCompany[];
  deals: HomeDeal[];
  open_closes: { company_id: string; company: string; period_end: string }[];
  plans: {
    record_id: string;
    record: string;
    plan_id: string;
    tax_year: number;
    status: string;
  }[];
};
export type DealParty = {
  id: string;
  name: string;
  kind: string;
  role: string;
};
export type Deal = {
  id: string;
  name: string;
  side: "buy" | "sell";
  stage: string;
  stages: { key: string; label: string }[];
  status: "active" | "closed" | "terminated";
  description: string;
  dates: Record<string, string>;
  terms: Record<string, string>;
  nwc: Record<string, string>;
  structure: { before?: StructEdge[]; after?: StructEdge[] };
  valuation_inputs: Record<string, string>;
  dscr_inputs: Record<string, string>;
  tax_inputs: Record<string, string | boolean>;
  parties: DealParty[];
  target: {
    company_id: string;
    name: string;
    deal_only: boolean;
    entity_id: string | null;
    return_form: string | null;
  } | null;
  updated_at: string;
};
export type StructEdge = { owner: string; owned: string; pct: string };
