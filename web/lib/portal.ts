import type { RecordKind } from "@/lib/types";

export type PortalComment = {
  id: string;
  section: string;
  section_label: string;
  body: string;
  author: string;
  author_kind: "client" | "firm";
  resolved: boolean;
  created_at: string;
};

export type PortalMe = {
  name: string;
  email: string;
  is_firm: boolean;
  records: { id: string; name: string; kind: RecordKind }[];
};

export type SharedPlan = {
  id: string;
  version: number;
  shared_at: string | null;
  summary: Partial<
    Record<
      | "projected_total_tax"
      | "projected_federal_tax"
      | "individual_state_tax"
      | "entity_state_tax",
      string
    >
  >;
};

export type PortalRecord = {
  id: string;
  name: string;
  kind: RecordKind;
  plans: {
    id: string;
    tax_year: number;
    status: string;
    deliverables: SharedPlan[];
  }[];
  returns: {
    id: string;
    label: string;
    tax_year: number;
    status: string;
    documents: { id: string; name: string; payer: string; status: string }[];
  }[];
  deal: {
    stage: string;
    status: string;
    description: string;
    dates: Record<string, string>;
    requests: {
      id: string;
      category: string;
      request: string;
      status: string;
      due_date: string | null;
    }[];
  } | null;
  comments: PortalComment[];
};

export const RETURN_STATUS: Record<string, string> = {
  in_prep: "In preparation",
  in_review: "In review",
  ready: "Ready to file",
  filed: "Filed",
};

export const DOC_STATUS: Record<string, string> = {
  requested: "Requested",
  received: "Received",
  reviewed: "Received",
  na: "Not needed",
};
