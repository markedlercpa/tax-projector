/** Tax compliance returns: types mirror api/app/services/compliance.py. Amounts are strings. */

export type ReturnStatus = "in_prep" | "in_review" | "ready" | "filed";

export const STATUS_LABEL: Record<ReturnStatus, string> = {
  in_prep: "In prep",
  in_review: "In review",
  ready: "Ready to file",
  filed: "Filed",
};

export type Section = {
  key: string;
  label: string;
  prepared_by?: string;
  prepared_at?: string;
  reviewed_by?: string;
  reviewed_at?: string;
};

export type TaxReturn = {
  id: string;
  tenant_id: string;
  tax_year: number;
  kind: "business" | "individual";
  entity_id: string | null;
  taxpayer_id: string | null;
  name: string;
  return_form: string;
  period_end: string;
  status: ReturnStatus;
  preparer: string;
  reviewer: string;
  due_date: string | null;
  settings: {
    inputs?: Record<string, string>;
    apportionment?: Apportionment;
    owners?: Record<string, Record<string, string>>;
    m2?: { beginning?: string };
  };
  sections: Section[];
  created_at: string;
  updated_at: string;
  notes?: string[];
};

export type Subject = {
  kind: "entity" | "taxpayer";
  id: string;
  name: string;
  form: string;
};

export type Check = { key: string; ok: boolean; label: string };

export type TbRow = {
  account_id: string;
  name: string;
  acct_type: string;
  category: string | null;
  suggested_category: string | null;
  category_name: string;
  pl_section: string;
  is_pl: boolean;
  unadjusted: string;
  aje: string;
  adjusted: string;
};

export type Aje = {
  id: string;
  number: number;
  description: string;
  lines: { account_id: string; account: string; amount: string }[];
  created_by: string;
  created_at: string;
};

export type BookTaxRow = {
  id: string;
  position: number;
  description: string;
  kind: "temporary" | "permanent";
  m1_line: string;
  m3_line: string;
  amount: string;
  beginning_cumulative: string;
  ending_cumulative: string;
  book_amount: string | null;
  authority: string;
  note: string;
};

export type MLine = {
  form: string;
  schedule: string;
  line: string;
  label: string;
  side: string;
  auto_key: string;
  authority: string;
};

export type FactorSet = {
  sales?: string;
  payroll?: string;
  property_begin?: string;
  property_end?: string;
};

export type Apportionment = {
  everywhere: FactorSet;
  states: (FactorSet & { state: string })[];
};

export type AssetRow = {
  asset_id: string;
  description: string;
  class_key: string;
  placed_in_service: string;
  cost: string;
  book_method: string;
  tax_begin: string;
  sec179: string;
  bonus: string;
  macrs: string;
  tax_current: string;
  tax_end: string;
  book_begin: string;
  book_current: string;
  book_end: string;
  disposed: boolean;
  tax_gain: string;
  book_gain: string;
};

export type BusinessWorkpaper = {
  return: TaxReturn;
  entity: { id: string; name: string; state: string; fye_month: number };
  trial_balance: {
    period_end: string;
    loaded: boolean;
    rows: TbRow[];
    out_of_balance: string;
    book_income: string;
    unmapped: string[];
    balance_sheet: Record<string, string>;
  };
  ajes: Aje[];
  book_tax_rows: BookTaxRow[];
  m1: {
    book_income: string;
    additions: string;
    subtractions: string;
    income_per_return: string;
    lines: {
      line: string;
      side: string;
      amount: string;
      items: {
        key: string;
        label: string;
        amount: string;
        kind: string;
        source: string;
      }[];
    }[];
    flags: string[];
    expected: string | null;
    expected_label: string;
    difference: string | null;
  };
  m3: {
    required: boolean;
    reason: string;
    rows: {
      line: string;
      label: string;
      part: string;
      temporary: string;
      permanent: string;
      book_amount: string | null;
    }[];
    unclassified: string[];
  };
  temporary: {
    key: string;
    description: string;
    beginning: string;
    current: string;
    ending: string;
    source: string;
  }[];
  assets: {
    rows: AssetRow[];
    totals: Record<string, string>;
    has_assets: boolean;
    flags: string[];
  };
  apportionment: {
    everywhere: FactorSet;
    states: {
      state: string;
      inputs: FactorSet;
      result: {
        sales_factor: string | null;
        payroll_factor: string | null;
        property_factor: string | null;
        weights: Record<string, string>;
        pct: string | null;
        authority: string;
      } | null;
      apportioned_income?: string | null;
      flags: string[];
    }[];
    suggestions: FactorSet;
    base_income: string;
  };
  basis: {
    owners: {
      owner_id: string;
      owner_name: string;
      owner_kind: string;
      profit_pct: string;
      inputs: Record<string, string>;
      distributions_source: string;
      k1: Record<string, string> | null;
      result: Record<string, string | string[]> | null;
    }[];
    distributions_books: string;
  };
  m2: {
    title: string;
    rows: { label: string; amount: string }[];
    ending: string;
    authority: string;
    note: string;
  };
  preview: Record<string, unknown> | null;
  catalog: { m1: MLine[]; m3: MLine[] };
  checks: Check[];
  flags: string[];
  rates_verified: boolean;
  draft_notice: string;
};

export type DocFile = {
  id: string;
  item_id: string | null;
  name: string;
  media_type: string;
  size: number;
  uploaded_by: string;
  created_at: string;
  sharepoint: SharePointCopy;
};

export type SharePointCopy = {
  status: "" | "queued" | "synced" | "failed";
  url: string;
  error: string;
  synced_at: string | null;
};

export type DocItem = {
  id: string;
  position: number;
  item_key: string;
  category: string;
  name: string;
  payer: string;
  status: "requested" | "received" | "reviewed" | "na";
  data: Record<string, string>;
  fields: { key: string; label: string; kind: "amount" | "text" }[];
  in_precalc: boolean;
  linked_entity_id: string | null;
  note: string;
  documents: DocFile[];
  updated_by: string;
  updated_at: string;
};

export type DocTemplate = {
  key: string;
  category: string;
  name: string;
  fields: { key: string; label: string; kind: "amount" | "text" }[];
  precalc: boolean;
};

export type IndividualWorkpaper = {
  return: TaxReturn;
  taxpayer: { id: string; name: string; filing_status: string; state: string };
  items: DocItem[];
  unfiled_documents: DocFile[];
  templates: DocTemplate[];
  inputs: Record<string, string>;
  k1s: {
    item_id: string;
    name: string;
    source: string;
    ordinary_income: string;
    guaranteed_payments: string;
    interest: string;
    dividends: string;
    capital_gain: string;
    rental_income: string;
  }[];
  precalc: { lines: Record<string, string> } | null;
  outstanding: string[];
  no_amounts: string[];
  progress: { received: number; total: number };
  checks: Check[];
  flags: string[];
  rates_verified: boolean;
  draft_notice: string;
};

export type Binder = {
  id: string;
  version: number;
  status: "queued" | "ready" | "failed";
  pages: number;
  error: string;
  created_by: string;
  created_at: string;
  sharepoint: SharePointCopy;
};

export type CchLine = {
  document: string;
  payer: string;
  field: string;
  form: string;
  cch_field: string;
  value: string;
  source: string;
  instance: number;
};

export type CchReport = {
  prior_year: {
    year: string;
    return_type: string;
    client_id: string;
    name: string;
    uploaded_at: string | null;
  } | null;
  ready: boolean;
  lines: CchLine[];
  not_mapped: {
    document: string;
    payer: string;
    field: string;
    value: string;
  }[];
  flags: string[];
  alerts: {
    level: "MISSING" | "CHANGED" | "NEW";
    form: string;
    detail: string;
  }[];
  map_rows: number;
};
