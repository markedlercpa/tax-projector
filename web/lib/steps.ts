import type { StepKey } from "./types";

export const STEP_ORDER: StepKey[] = [
  "setup",
  "books",
  "mapping",
  "projections",
  "results",
  "deliverable",
];

export const STEP_HELP: Record<StepKey, string> = {
  setup: "Entities, owners, ownership and books source",
  books: "Pull, import or enter trial balances and check they balance",
  mapping: "Map accounts to tax categories and commit",
  projections: "Project the full year and add overrides",
  results: "Run the entity returns and the 1040s",
  deliverable: "Generate and download the Draft PDF",
};

export const stepHref = (tenantId: string, planId: string, key: StepKey) =>
  `/t/${tenantId}/plans/${planId}/${key}`;
