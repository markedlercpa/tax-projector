"use client";

import {
  CheckCircle2,
  ClipboardPaste,
  Download,
  FileUp,
  Plus,
  Save,
  Trash2,
  XCircle,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { Alert, Button, Select, Tabs, cx } from "@/components/ui";
import { get, post } from "@/lib/api";
import { dateOnly, friendly, sumCents, usd } from "@/lib/format";
import { cleanAmount, parseDelimited, rowsFromCells } from "@/lib/tb";
import type { Account } from "@/lib/types";

import type { TbRow } from "@/lib/tb";
type PeriodKey = "py_fye" | "py_ytd" | "cy_ytd";
type Periods = Record<PeriodKey, string>;

const PERIOD_KEYS: PeriodKey[] = ["py_fye", "py_ytd", "cy_ytd"];
const PERIOD_LABEL: Record<PeriodKey, string> = {
  py_fye: "Prior year end",
  py_ytd: "Prior year YTD",
  cy_ytd: "Current YTD",
};
const blankAmount = () => ({ debit: "", credit: "" });
const blankRow = (): TbRow => ({
  account: "",
  acct_type: "",
  py_fye: blankAmount(),
  py_ytd: blankAmount(),
  cy_ytd: blankAmount(),
});

function csvCell(v: string): string {
  return /[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v;
}

function templateCsv(periods: Periods, rows: TbRow[]): string {
  const head = ["Account", "Account type"];
  for (const k of PERIOD_KEYS)
    head.push(
      `${PERIOD_LABEL[k]} ${periods[k]} debit`,
      `${PERIOD_LABEL[k]} ${periods[k]} credit`,
    );
  const body = (rows.length ? rows : [blankRow()]).map((r) =>
    [
      r.account,
      r.acct_type,
      ...PERIOD_KEYS.flatMap((k) => [r[k].debit, r[k].credit]),
    ]
      .map(csvCell)
      .join(","),
  );
  return [head.map(csvCell).join(","), ...body].join("\n") + "\n";
}

function saveFile(name: string, text: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
}

export default function TbEditor({
  base,
  planBase,
  entityId,
  entityName,
  periods,
  defaultMode,
  lastBatchId,
  onSaved,
  onCancel,
}: {
  base: string;
  planBase: string;
  entityId: string;
  entityName: string;
  periods: Periods;
  defaultMode: "import" | "manual";
  lastBatchId: string | null;
  onSaved: () => Promise<void>;
  onCancel: () => void;
}) {
  const [mode, setMode] = useState<"import" | "manual">(defaultMode);
  const [rows, setRows] = useState<TbRow[]>(() =>
    Array.from({ length: 5 }, blankRow),
  );
  const [source, setSource] = useState<"import" | "manual">(defaultMode);
  const [fileName, setFileName] = useState("");
  const [paste, setPaste] = useState("");
  const [errors, setErrors] = useState<string[]>([]);
  const [types, setTypes] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    get<string[]>(`${base}/tb/account-types`)
      .then(setTypes)
      .catch(() => setTypes([]));
  }, [base]);

  const totals = useMemo(
    () =>
      PERIOD_KEYS.map((k) => {
        const d = sumCents(rows.map((r) => cleanAmount(r[k].debit)));
        const c = sumCents(rows.map((r) => cleanAmount(r[k].credit)));
        return { key: k, debit: d, credit: c, diff: sumCents([d, `-${c}`]) };
      }),
    [rows],
  );
  const filled = rows.filter((r) => r.account.trim());
  const balanced = totals.every((t) => Number(t.diff) === 0);

  function load(text: string, name: string) {
    const { rows: parsed, errors: errs } = rowsFromCells(parseDelimited(text));
    setErrors(errs);
    if (parsed.length === 0) {
      if (!errs.length)
        setErrors([
          "No account rows found. Check that the columns match the template.",
        ]);
      return;
    }
    setRows(parsed);
    setSource("import");
    setFileName(name);
    setMode("manual");
    toast.success(`Loaded ${parsed.length} accounts. Review below, then save.`);
  }

  async function onFile(f: File | undefined) {
    if (!f) return;
    if (/\.xlsx?$/i.test(f.name)) {
      setErrors([
        "Excel workbooks can't be read directly. In Excel, choose File, Save As, CSV, or copy the rows and paste them below.",
      ]);
      return;
    }
    load(await f.text(), f.name);
    if (fileRef.current) fileRef.current.value = "";
  }

  async function startFromLast() {
    if (!lastBatchId) return;
    try {
      const [lines, accts] = await Promise.all([
        get<
          {
            as_of: string;
            account: string;
            account_id: string;
            debit: string;
            credit: string;
          }[]
        >(`${base}/batches/${lastBatchId}/lines`),
        get<Account[]>(`${base}/entities/${entityId}/accounts`),
      ]);
      const typeOf = new Map(accts.map((a) => [a.id, a.acct_type]));
      const byAcct = new Map<string, TbRow>();
      for (const l of lines) {
        const r = byAcct.get(l.account_id) ?? {
          ...blankRow(),
          account: l.account,
          acct_type: typeOf.get(l.account_id) ?? "",
        };
        const k = PERIOD_KEYS.find((p) => periods[p] === l.as_of);
        if (k)
          r[k] = {
            debit: Number(l.debit) ? l.debit : "",
            credit: Number(l.credit) ? l.credit : "",
          };
        byAcct.set(l.account_id, r);
      }
      setRows([...byAcct.values()]);
      setSource("manual");
      setLoaded(true);
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  function setCell(i: number, fn: (r: TbRow) => TbRow) {
    setRows((rs) => rs.map((r, j) => (j === i ? fn(r) : r)));
  }

  async function save() {
    setErrors([]);
    if (filled.length === 0) {
      setErrors(["Enter at least one account."]);
      return;
    }
    setSaving(true);
    try {
      await post(`${planBase}/entities/${entityId}/tb`, {
        source,
        file_name: fileName,
        rows: filled.map((r) => ({
          account: r.account.trim(),
          acct_type: r.acct_type,
          py_fye: {
            debit: cleanAmount(r.py_fye.debit),
            credit: cleanAmount(r.py_fye.credit),
          },
          py_ytd: {
            debit: cleanAmount(r.py_ytd.debit),
            credit: cleanAmount(r.py_ytd.credit),
          },
          cy_ytd: {
            debit: cleanAmount(r.cy_ytd.debit),
            credit: cleanAmount(r.cy_ytd.credit),
          },
        })),
      });
      toast.success(
        `Trial balance saved for ${entityName}.${balanced ? "" : " It does not balance yet."}`,
      );
      await onSaved();
    } catch (e) {
      setErrors([friendly(e)]);
    } finally {
      setSaving(false);
    }
  }

  const amountInput = (i: number, k: PeriodKey, side: "debit" | "credit") => (
    <input
      aria-label={`${PERIOD_LABEL[k]} ${side}, row ${i + 1}`}
      inputMode="decimal"
      className="w-full min-w-[6.5rem] rounded border border-transparent bg-transparent px-2 py-1 text-right text-sm tabular-nums hover:border-slate-200 focus:border-brand-500 focus:outline-none focus:ring-1 focus:ring-brand-500/30"
      value={rows[i]?.[k][side] ?? ""}
      onChange={(e) =>
        setCell(i, (r) => ({ ...r, [k]: { ...r[k], [side]: e.target.value } }))
      }
    />
  );

  return (
    <div className="space-y-4">
      <Tabs
        value={mode}
        onChange={setMode}
        items={[
          {
            value: "import",
            label: (
              <>
                <FileUp className="h-4 w-4" />
                Import file
              </>
            ),
          },
          {
            value: "manual",
            label: (
              <>
                <Plus className="h-4 w-4" />
                Enter or review
              </>
            ),
          },
        ]}
      />

      {mode === "import" && (
        <div className="space-y-4">
          <p className="text-sm text-slate-600">
            Use the template: one row per account, with a debit and a credit for
            each period. Leave amounts blank where an account has no balance.
          </p>
          <div className="flex flex-wrap gap-2">
            <Button
              variant="secondary"
              size="sm"
              icon={<Download className="h-4 w-4" />}
              onClick={() =>
                saveFile(
                  `${entityName} Trial Balance Template.csv`,
                  templateCsv(periods, []),
                )
              }
            >
              Download template
            </Button>
            <Button
              size="sm"
              icon={<FileUp className="h-4 w-4" />}
              onClick={() => fileRef.current?.click()}
            >
              Choose CSV file
            </Button>
            <input
              ref={fileRef}
              type="file"
              accept=".csv,.txt,text/csv"
              className="hidden"
              onChange={(e) => void onFile(e.target.files?.[0])}
            />
          </div>
          <div className="space-y-2">
            <label
              htmlFor={`paste-${entityId}`}
              className="block text-sm font-medium text-slate-700"
            >
              Or paste rows from Excel
            </label>
            <textarea
              id={`paste-${entityId}`}
              rows={5}
              className="block w-full rounded-md border border-slate-300 px-3 py-2 font-mono text-xs shadow-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/30"
              placeholder={"Operating Cash\tBank\t180000\t\t165000\t\t200000\t"}
              value={paste}
              onChange={(e) => setPaste(e.target.value)}
            />
            <Button
              variant="secondary"
              size="sm"
              icon={<ClipboardPaste className="h-4 w-4" />}
              disabled={!paste.trim()}
              onClick={() => load(paste, "Pasted from Excel")}
            >
              Load pasted rows
            </Button>
          </div>
          <p className="text-xs text-slate-500">
            Periods: prior year end {dateOnly(periods.py_fye)}, prior year YTD{" "}
            {dateOnly(periods.py_ytd)}, current YTD {dateOnly(periods.cy_ytd)}.
            Income statement accounts are year-to-date totals as of each date.
          </p>
        </div>
      )}

      {mode === "manual" && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2 text-sm text-slate-600">
            {fileName ? (
              <span>Loaded from {fileName}. Edit anything before saving.</span>
            ) : (
              <span>
                Type each account and its balances. Debits and credits are
                positive amounts.
              </span>
            )}
            {lastBatchId && !loaded && !fileName && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => void startFromLast()}
              >
                Start from the last trial balance
              </Button>
            )}
          </div>
          <div className="overflow-x-auto rounded-lg border border-slate-200">
            <table className="w-full border-collapse text-sm">
              <thead className="bg-slate-50 text-xs text-slate-600">
                <tr>
                  <th
                    rowSpan={2}
                    className="min-w-[14rem] px-2 py-2 text-left font-medium"
                  >
                    Account
                  </th>
                  <th
                    rowSpan={2}
                    className="min-w-[10rem] px-2 py-2 text-left font-medium"
                  >
                    Type
                  </th>
                  {PERIOD_KEYS.map((k) => (
                    <th
                      key={k}
                      colSpan={2}
                      className="border-l border-slate-200 px-2 pt-2 text-center font-medium"
                    >
                      {PERIOD_LABEL[k]}
                      <span className="block font-normal text-slate-500">
                        {dateOnly(periods[k])}
                      </span>
                    </th>
                  ))}
                  <th rowSpan={2} className="w-0" />
                </tr>
                <tr>
                  {PERIOD_KEYS.map((k) => (
                    <Fragment2 key={k} />
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={i} className="border-t border-slate-100">
                    <td className="px-1 py-0.5">
                      <input
                        aria-label={`Account name, row ${i + 1}`}
                        className="w-full rounded border border-transparent bg-transparent px-2 py-1 text-sm hover:border-slate-200 focus:border-brand-500 focus:outline-none focus:ring-1 focus:ring-brand-500/30"
                        value={r.account}
                        placeholder="Account name"
                        onChange={(e) =>
                          setCell(i, (x) => ({ ...x, account: e.target.value }))
                        }
                      />
                    </td>
                    <td className="px-1 py-0.5">
                      <Select
                        aria-label={`Account type, row ${i + 1}`}
                        className="h-8 py-0 text-sm"
                        value={r.acct_type}
                        onChange={(e) =>
                          setCell(i, (x) => ({
                            ...x,
                            acct_type: e.target.value,
                          }))
                        }
                      >
                        <option value="">Not set</option>
                        {(types.length
                          ? types
                          : r.acct_type
                            ? [r.acct_type]
                            : []
                        ).map((t) => (
                          <option key={t} value={t}>
                            {t}
                          </option>
                        ))}
                        {r.acct_type &&
                          types.length > 0 &&
                          !types.includes(r.acct_type) && (
                            <option value={r.acct_type}>
                              {r.acct_type} (not recognized)
                            </option>
                          )}
                      </Select>
                    </td>
                    {PERIOD_KEYS.map((k) => (
                      <Fragment3
                        key={k}
                        first={amountInput(i, k, "debit")}
                        second={amountInput(i, k, "credit")}
                      />
                    ))}
                    <td className="px-1">
                      <button
                        type="button"
                        aria-label={`Remove row ${i + 1}`}
                        className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-rose-600"
                        onClick={() =>
                          setRows((rs) =>
                            rs.length > 1
                              ? rs.filter((_, j) => j !== i)
                              : [blankRow()],
                          )
                        }
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot className="bg-slate-50 text-sm font-medium">
                <tr className="border-t border-slate-200">
                  <td className="px-3 py-2" colSpan={2}>
                    Totals
                  </td>
                  {totals.map((t) => (
                    <Fragment3
                      key={t.key}
                      first={
                        <span className="block px-2 text-right tabular-nums">
                          {usd(t.debit)}
                        </span>
                      }
                      second={
                        <span className="block px-2 text-right tabular-nums">
                          {usd(t.credit)}
                        </span>
                      }
                    />
                  ))}
                  <td />
                </tr>
                <tr>
                  <td className="px-3 pb-2" colSpan={2} />
                  {totals.map((t) => (
                    <td
                      key={t.key}
                      colSpan={2}
                      className="border-l border-slate-200 px-2 pb-2 text-center text-xs"
                    >
                      {Number(t.diff) === 0 ? (
                        <span className="inline-flex items-center gap-1 text-emerald-700">
                          <CheckCircle2 className="h-3.5 w-3.5" aria-hidden />{" "}
                          Balanced
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 text-rose-700">
                          <XCircle className="h-3.5 w-3.5" aria-hidden /> Off by{" "}
                          {usd(t.diff.replace("-", ""))}
                        </span>
                      )}
                    </td>
                  ))}
                  <td />
                </tr>
              </tfoot>
            </table>
          </div>
          <Button
            variant="ghost"
            size="sm"
            icon={<Plus className="h-4 w-4" />}
            onClick={() => setRows((rs) => [...rs, blankRow()])}
          >
            Add row
          </Button>
        </div>
      )}

      {errors.length > 0 && (
        <Alert tone="bad">
          <ul className="list-disc space-y-1 pl-4">
            {errors.slice(0, 8).map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        </Alert>
      )}

      <div
        className={cx(
          "flex flex-wrap items-center justify-end gap-2 border-t border-slate-100 pt-4",
        )}
      >
        {mode === "manual" && !balanced && filled.length > 0 && (
          <span className="mr-auto text-xs text-slate-500">
            You can save an unbalanced trial balance, but it can&apos;t be
            committed until it balances.
          </span>
        )}
        <Button variant="secondary" onClick={onCancel}>
          Cancel
        </Button>
        {mode === "manual" && (
          <Button
            variant="secondary"
            icon={<Download className="h-4 w-4" />}
            disabled={filled.length === 0}
            onClick={() =>
              saveFile(
                `${entityName} Trial Balance.csv`,
                templateCsv(periods, filled),
              )
            }
          >
            Export CSV
          </Button>
        )}
        <Button
          icon={<Save className="h-4 w-4" />}
          loading={saving}
          disabled={mode !== "manual" || filled.length === 0}
          onClick={() => void save()}
        >
          Save trial balance
        </Button>
      </div>
    </div>
  );
}

function Fragment2() {
  return (
    <>
      <th className="border-l border-slate-200 px-2 pb-2 text-right font-normal text-slate-500">
        Debit
      </th>
      <th className="px-2 pb-2 text-right font-normal text-slate-500">
        Credit
      </th>
    </>
  );
}

function Fragment3({
  first,
  second,
}: {
  first: React.ReactNode;
  second: React.ReactNode;
}) {
  return (
    <>
      <td className="border-l border-slate-100 px-1 py-0.5">{first}</td>
      <td className="px-1 py-0.5">{second}</td>
    </>
  );
}
