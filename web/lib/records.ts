export const DEAL_STAGE_LABELS: Record<string, string> = {
  readiness: "Readiness",
  cim: "CIM",
  marketing: "Marketing",
  screening: "Screening",
  ioi: "IOI",
  loi: "LOI",
  diligence: "Diligence",
  close: "Close",
};

export const DEAL_STAGES: Record<"buy" | "sell", string[]> = {
  sell: ["readiness", "cim", "marketing", "loi", "diligence", "close"],
  buy: ["screening", "ioi", "loi", "diligence", "close"],
};

export const SIDE_LABEL = { buy: "Buyside", sell: "Sellside" } as const;

export function recordHref(kind: string, id: string): string {
  return kind === "deal"
    ? `/t/${id}/deal`
    : kind === "company"
      ? `/t/${id}/finance`
      : `/t/${id}`;
}
