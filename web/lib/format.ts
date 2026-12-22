/** Whole dollars with thousands separators; negatives in parentheses (accounting style). */
export function money(v: string | number | null | undefined): string {
  if (v === null || v === undefined || v === "") return "";
  const n = Number(v);
  if (Number.isNaN(n)) return String(v);
  const s = Math.abs(n).toLocaleString("en-US", {
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  });
  return n < 0 ? `(${s})` : s;
}

export function usd(v: string | number | null | undefined): string {
  const m = money(v);
  if (!m) return "";
  return m.startsWith("(") ? `($${m.slice(1)}` : `$${m}`;
}

/** Display-only sum of decimal strings, exact to the cent. Tax math stays on the server. */
export function sumCents(values: (string | null | undefined)[]): string {
  let cents = 0;
  for (const v of values) if (v) cents += Math.round(Number(v) * 100);
  return (cents / 100).toFixed(2);
}

export function dateTime(v: string | null | undefined): string {
  if (!v) return "";
  return new Date(v).toLocaleString("en-US", {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

export function dateOnly(v: string | null | undefined): string {
  if (!v) return "";
  const [y = 0, m = 1, d = 1] = v.slice(0, 10).split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("en-US", {
    dateStyle: "medium",
  });
}

export function pct(v: string | number): string {
  return `${Number(v).toLocaleString("en-US", { maximumFractionDigits: 2 })}%`;
}

export const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

export const FILING_STATUS: Record<string, string> = {
  mfj: "Married filing jointly",
  single: "Single",
  hoh: "Head of household",
  mfs: "Married filing separately",
};

export const STATES: { value: string; label: string }[] = [
  { value: "", label: "Not set" },
  { value: "MD", label: "Maryland" },
  { value: "VA", label: "Virginia" },
  { value: "DC", label: "District of Columbia" },
  { value: "other", label: "Other state (not modeled)" },
];

export const QBO_STATUS: Record<
  string,
  { label: string; tone: "good" | "warn" | "bad" | "neutral" }
> = {
  connected: { label: "Connected", tone: "good" },
  needs_reauth: { label: "Needs reconnect", tone: "warn" },
  refresh_failed: { label: "Refresh failed", tone: "bad" },
  disconnected: { label: "Disconnected", tone: "neutral" },
  not_connected: { label: "Not connected", tone: "neutral" },
};

/** Turn API errors into a sentence a preparer can act on. */
export function friendly(err: unknown): string {
  const e = err as { status?: number; message?: string };
  if (e.status === 403) return "Your role does not allow this action.";
  if (e.status === 404)
    return "Not found. It may have been removed, or you are not on this client's team.";
  if (e.status === 401) return "Your session expired. Sign in again.";
  const msg = e.message ?? "Something went wrong.";
  return /[.!?]$/.test(msg) ? msg : `${msg}.`;
}

export const RETURN_FORMS: { value: string; label: string; short: string }[] = [
  { value: "1120-S", label: "Form 1120-S (S corporation)", short: "S corp" },
  {
    value: "1065",
    label: "Form 1065 (partnership or multi-member LLC)",
    short: "Partnership",
  },
  { value: "1120", label: "Form 1120 (C corporation)", short: "C corp" },
  {
    value: "Schedule C",
    label: "Schedule C (sole proprietor or single-member LLC)",
    short: "Schedule C",
  },
  {
    value: "Disregarded",
    label: "Disregarded entity (rolls into its owner)",
    short: "Disregarded",
  },
];

export const BOOKS_SOURCES: { value: string; label: string; short: string }[] =
  [
    { value: "qbo", label: "QuickBooks Online (connect)", short: "QuickBooks" },
    {
      value: "import",
      label: "Import a trial balance file (CSV or paste from Excel)",
      short: "File import",
    },
    {
      value: "manual",
      label: "Enter the trial balance by hand",
      short: "Manual entry",
    },
  ];
