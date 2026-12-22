"use client";

import { CloudDownload, Trash2, Upload } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import ConfirmDialog, { type ConfirmRequest } from "@/components/ConfirmDialog";
import { useFinance } from "@/components/finance/FinanceContext";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  Field,
  Input,
  Modal,
  Select,
  Spinner,
  Tabs,
  cx,
} from "@/components/ui";
import { ApiError, del, get, patch, post } from "@/lib/api";
import {
  GROUP_LABELS,
  type FinAccountRow,
  type Statements,
  lastMonthEnd,
  monthEndOf,
  monthLabel,
} from "@/lib/finance";
import { dateTime, friendly, money } from "@/lib/format";

type View = "pl" | "bs" | "cf" | "mapping";
const PL_ORDER: [string, string][] = [
  ["revenue", "Revenue"],
  ["cogs", "Cost of revenue"],
  ["gross_profit", "Gross profit"],
  ["opex", "Operating expenses"],
  ["other_income", "Other income"],
  ["other_expense", "Other expense"],
  ["ebitda", "EBITDA"],
  ["depreciation", "Depreciation and amortization"],
  ["interest", "Interest expense"],
  ["income_tax", "Income taxes"],
  ["net_income", "Net income"],
];
const TOTALS = new Set(["gross_profit", "ebitda", "net_income"]);
const BS_ASSETS = [
  "cash",
  "ar",
  "inventory",
  "other_current_assets",
  "fixed_assets",
  "other_assets",
];
const BS_LIABS = [
  "ap",
  "credit_cards",
  "accrued_liabilities",
  "deferred_revenue",
  "current_debt",
  "long_term_debt",
];

export default function BooksPage() {
  const { overview, eBase, reload } = useFinance();
  const [stm, setStm] = useState<Statements | null>(null);
  const [end, setEnd] = useState("");
  const [months, setMonths] = useState(6);
  const [view, setView] = useState<View>("pl");
  const [accounts, setAccounts] = useState<FinAccountRow[] | null>(null);
  const [pullOpen, setPullOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [confirmReq, setConfirmReq] = useState<ConfirmRequest | null>(null);
  const [expand, setExpand] = useState<Record<string, boolean>>({});
  const o = overview!;
  const latest = o.periods.at(-1)?.period_end ?? "";
  const pulling = o.books.last_pull?.status === "queued";

  const load = useCallback(async () => {
    if (!eBase) return;
    const q = new URLSearchParams({ months: String(months) });
    if (end) q.set("end", end);
    try {
      setStm(await get<Statements>(`${eBase}/statements?${q}`));
    } catch (e) {
      toast.error(friendly(e));
    }
  }, [eBase, end, months]);
  useEffect(() => {
    void load();
  }, [load, o.periods.length]);

  useEffect(() => {
    if (view === "mapping" && eBase)
      void get<FinAccountRow[]>(`${eBase}/accounts`).then(setAccounts);
  }, [view, eBase]);

  useEffect(() => {
    if (!pulling) return;
    const t = setInterval(() => void reload(), 4000);
    return () => clearInterval(t);
  }, [pulling, reload]);

  const periods = stm?.periods ?? [];
  const cfBy = useMemo(
    () =>
      Object.fromEntries((stm?.cash_flows ?? []).map((c) => [c.period_end, c])),
    [stm],
  );

  async function setGroup(a: FinAccountRow, g: string) {
    try {
      await patch(`${eBase}/accounts/${a.id}`, {
        fin_group: g === "" ? null : g,
      });
      setAccounts(await get<FinAccountRow[]>(`${eBase}/accounts`));
      void load();
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  return (
    <div className="space-y-6">
      <Card
        title="Monthly books"
        description="Month-end trial balances feed every report in this section. Pull from QuickBooks (read only) or import a trial balance."
        actions={
          o.can_edit && (
            <>
              {o.qbo_connected && (
                <Button
                  icon={<CloudDownload className="h-4 w-4" />}
                  onClick={() => setPullOpen(true)}
                  loading={pulling}
                >
                  {pulling ? "Pulling" : "Pull from QuickBooks"}
                </Button>
              )}
              <Button
                variant="secondary"
                icon={<Upload className="h-4 w-4" />}
                onClick={() => setImportOpen(true)}
              >
                Import trial balance
              </Button>
            </>
          )
        }
      >
        {o.books.last_pull && (
          <p className="mb-3 text-sm text-slate-600">
            Last QuickBooks pull {dateTime(o.books.last_pull.at)}:{" "}
            <Badge
              tone={
                o.books.last_pull.status === "ok"
                  ? "good"
                  : o.books.last_pull.status === "failed"
                    ? "bad"
                    : "info"
              }
            >
              {o.books.last_pull.status}
            </Badge>{" "}
            {o.books.last_pull.error}
          </p>
        )}
        {!o.qbo_connected && (
          <p className="mb-3 text-sm text-slate-500">
            QuickBooks is not connected for this company. Connect it from a
            plan&apos;s Books step, or import trial balances here.
          </p>
        )}
        {o.periods.length === 0 ? (
          <EmptyState
            title="No months loaded"
            description="Pull or import at least two consecutive month ends to see monthly activity."
          />
        ) : (
          <div className="flex flex-wrap gap-2">
            {o.periods.map((p) => (
              <span
                key={p.period_end}
                className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-3 py-1 text-xs text-slate-700"
              >
                {monthLabel(p.period_end)}
                <span className="text-slate-400">({p.source})</span>
                {o.can_edit && (
                  <button
                    aria-label={`Remove ${monthLabel(p.period_end)}`}
                    className="text-slate-400 hover:text-rose-600"
                    onClick={() =>
                      setConfirmReq({
                        title: `Remove ${monthLabel(p.period_end)}?`,
                        body: "The month's balances are removed from this section. Plans and QuickBooks are not changed.",
                        confirmLabel: "Remove month",
                        run: async () => {
                          await del(`${eBase}/periods/${p.period_end}`);
                          await reload();
                        },
                      })
                    }
                  >
                    <Trash2 className="h-3 w-3" />
                  </button>
                )}
              </span>
            ))}
          </div>
        )}
      </Card>

      {o.periods.length > 0 && (
        <Card
          title="Financial statements"
          actions={
            <>
              <Select
                value={end || latest}
                onChange={(e) => setEnd(e.target.value)}
                className="w-40"
                aria-label="Through month"
              >
                {[...o.periods].reverse().map((p) => (
                  <option key={p.period_end} value={p.period_end}>
                    Through {monthLabel(p.period_end)}
                  </option>
                ))}
              </Select>
              <Select
                value={months}
                onChange={(e) => setMonths(Number(e.target.value))}
                className="w-32"
                aria-label="Months shown"
              >
                {[3, 6, 12, 24].map((n) => (
                  <option key={n} value={n}>
                    {n} months
                  </option>
                ))}
              </Select>
            </>
          }
        >
          <Tabs
            value={view}
            onChange={setView}
            items={[
              { value: "pl", label: "Income statement" },
              { value: "bs", label: "Balance sheet" },
              { value: "cf", label: "Cash flow" },
              { value: "mapping", label: "Account groups" },
            ]}
          />
          {stm?.flags.length ? (
            <div className="mb-3">
              <Alert tone="warn">{stm.flags.join(" ")}</Alert>
            </div>
          ) : null}
          {!stm ? (
            <Spinner />
          ) : view === "mapping" ? (
            !accounts ? (
              <Spinner />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b text-left text-xs uppercase text-slate-500">
                      <th className="py-2">Account</th>
                      <th>QuickBooks type</th>
                      <th>Statement group</th>
                    </tr>
                  </thead>
                  <tbody>
                    {accounts.map((a) => (
                      <tr key={a.id} className="border-b border-slate-100">
                        <td className="py-1.5">{a.name}</td>
                        <td className="text-slate-500">{a.acct_type}</td>
                        <td>
                          <Select
                            value={a.fin_group ?? ""}
                            disabled={!o.can_edit}
                            onChange={(e) => void setGroup(a, e.target.value)}
                            className={cx(
                              "h-8 w-72",
                              !a.group && "border-rose-300",
                            )}
                          >
                            <option value="">
                              Default:{" "}
                              {a.default_group
                                ? GROUP_LABELS[a.default_group]
                                : "none (left out)"}
                            </option>
                            {Object.entries(GROUP_LABELS).map(([k, v]) => (
                              <option key={k} value={k}>
                                {v}
                              </option>
                            ))}
                          </Select>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          ) : periods.length === 0 ? (
            <EmptyState
              title="Not enough months"
              description="Monthly activity needs the prior month end (or a fiscal year start)."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[640px] text-sm tabular-nums">
                <thead>
                  <tr className="border-b text-xs uppercase text-slate-500">
                    <th className="py-2 text-left">&nbsp;</th>
                    {periods.map((p) => (
                      <th key={p.period_end} className="px-2 text-right">
                        {monthLabel(p.period_end)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {view === "pl" &&
                    PL_ORDER.map(([k, label]) => {
                      const lines = periods[0]?.pl_lines[k] !== undefined;
                      const open = expand[k];
                      const names = lines
                        ? Array.from(
                            new Set(
                              periods.flatMap((p) =>
                                (p.pl_lines[k] ?? []).map((l) => l.name),
                              ),
                            ),
                          )
                        : [];
                      return [
                        <tr
                          key={k}
                          className={cx(
                            "border-b border-slate-100",
                            TOTALS.has(k) && "font-semibold",
                          )}
                        >
                          <td className="py-1.5">
                            {names.length > 0 ? (
                              <button
                                className="hover:underline"
                                onClick={() =>
                                  setExpand({ ...expand, [k]: !open })
                                }
                              >
                                {open ? "▾" : "▸"} {label}
                              </button>
                            ) : (
                              label
                            )}
                          </td>
                          {periods.map((p) => (
                            <td key={p.period_end} className="px-2 text-right">
                              {money(p.summary[k] ?? p.pl[k])}
                            </td>
                          ))}
                        </tr>,
                        ...(open
                          ? names.map((n) => (
                              <tr
                                key={`${k}-${n}`}
                                className="border-b border-slate-50 text-slate-500"
                              >
                                <td className="py-1 pl-6">{n}</td>
                                {periods.map((p) => (
                                  <td
                                    key={p.period_end}
                                    className="px-2 text-right"
                                  >
                                    {money(
                                      (p.pl_lines[k] ?? []).find(
                                        (l) => l.name === n,
                                      )?.amount ?? "0",
                                    )}
                                  </td>
                                ))}
                              </tr>
                            ))
                          : []),
                      ];
                    })}
                  {view === "bs" && (
                    <>
                      {BS_ASSETS.map((k) => (
                        <tr key={k} className="border-b border-slate-100">
                          <td className="py-1.5">{GROUP_LABELS[k]}</td>
                          {periods.map((p) => (
                            <td key={p.period_end} className="px-2 text-right">
                              {money(p.bs[k])}
                            </td>
                          ))}
                        </tr>
                      ))}
                      <SumRow
                        label="Total assets"
                        k="total_assets"
                        periods={periods}
                      />
                      {BS_LIABS.map((k) => (
                        <tr key={k} className="border-b border-slate-100">
                          <td className="py-1.5">{GROUP_LABELS[k]}</td>
                          {periods.map((p) => (
                            <td key={p.period_end} className="px-2 text-right">
                              {money(p.bs[k])}
                            </td>
                          ))}
                        </tr>
                      ))}
                      <SumRow
                        label="Total liabilities"
                        k="total_liabilities"
                        periods={periods}
                      />
                      <SumRow
                        label="Equity (including income to date)"
                        k="equity"
                        periods={periods}
                      />
                      <tr className="text-xs text-slate-500">
                        <td className="py-1.5">Out of balance</td>
                        {periods.map((p) => (
                          <td
                            key={p.period_end}
                            className={cx(
                              "px-2 text-right",
                              Number(p.out_of_balance) !== 0 && "text-rose-600",
                            )}
                          >
                            {money(p.out_of_balance)}
                          </td>
                        ))}
                      </tr>
                    </>
                  )}
                  {view === "cf" &&
                    (
                      [
                        ["net_income", "Net income"],
                        ["depreciation", "Depreciation and amortization"],
                        ["operating", "Operating cash flow"],
                        ["investing", "Investing"],
                        ["financing_debt", "Debt borrowed (repaid)"],
                        [
                          "financing_equity",
                          "Owner contributions (distributions)",
                        ],
                        ["net_change", "Net change in cash"],
                        ["ending_cash", "Ending cash"],
                      ] as const
                    ).map(([k, label]) => (
                      <tr
                        key={k}
                        className={cx(
                          "border-b border-slate-100",
                          ["operating", "net_change"].includes(k) &&
                            "font-semibold",
                        )}
                      >
                        <td className="py-1.5">{label}</td>
                        {periods.map((p) => (
                          <td key={p.period_end} className="px-2 text-right">
                            {cfBy[p.period_end]
                              ? money(cfBy[p.period_end]![k])
                              : ""}
                          </td>
                        ))}
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}
      <PullModal open={pullOpen} onOpenChange={setPullOpen} />
      <ImportModal open={importOpen} onOpenChange={setImportOpen} />
      <ConfirmDialog request={confirmReq} onClose={() => setConfirmReq(null)} />
    </div>
  );
}

function SumRow({
  label,
  k,
  periods,
}: {
  label: string;
  k: string;
  periods: Statements["periods"];
}) {
  return (
    <tr className="border-b border-slate-200 font-semibold">
      <td className="py-1.5">{label}</td>
      {periods.map((p) => (
        <td key={p.period_end} className="px-2 text-right">
          {money(p.summary[k])}
        </td>
      ))}
    </tr>
  );
}

function PullModal({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
}) {
  const { eBase, reload, overview } = useFinance();
  const [form, setForm] = useState({
    through: lastMonthEnd(),
    months: "24",
    basis: overview?.books.basis ?? "Accrual",
  });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  async function run() {
    setBusy(true);
    setErr("");
    try {
      await post(`${eBase}/pull`, {
        through: monthEndOf(form.through),
        months: Number(form.months),
        basis: form.basis,
      });
      toast.success("Pull queued. Months appear as they load.");
      onOpenChange(false);
      await reload();
    } catch (e) {
      setErr(friendly(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      open={open}
      onOpenChange={onOpenChange}
      title="Pull from QuickBooks"
      description="Read-only. Pulls a month-end trial balance for each month and the A/R and A/P aging as of the last month."
      footer={
        <>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={run} loading={busy}>
            Pull
          </Button>
        </>
      }
    >
      {err && <Alert tone="bad">{err}</Alert>}
      <Field label="Through month end">
        <Input
          type="date"
          value={form.through}
          onChange={(e) => setForm({ ...form, through: e.target.value })}
        />
      </Field>
      <Field
        label="Months"
        hint="Up to 36. Twelve or more gives trailing-twelve-month figures; 24 gives prior-year comparisons."
      >
        <Input
          type="number"
          min={1}
          max={36}
          value={form.months}
          onChange={(e) => setForm({ ...form, months: e.target.value })}
        />
      </Field>
      <Field label="Basis">
        <Select
          value={form.basis}
          onChange={(e) => setForm({ ...form, basis: e.target.value })}
        >
          <option>Accrual</option>
          <option>Cash</option>
        </Select>
      </Field>
    </Modal>
  );
}

function ImportModal({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
}) {
  const { eBase, reload } = useFinance();
  const [periodEnd, setPeriodEnd] = useState(lastMonthEnd());
  const [csv, setCsv] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [details, setDetails] = useState<string[]>([]);
  async function run() {
    setBusy(true);
    setErr("");
    setDetails([]);
    try {
      await post(`${eBase}/balances`, {
        period_end: monthEndOf(periodEnd),
        csv,
        source: "import",
      });
      toast.success("Trial balance imported");
      setCsv("");
      onOpenChange(false);
      await reload();
    } catch (e) {
      setErr(friendly(e));
      if (e instanceof ApiError) setDetails(e.details);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      open={open}
      onOpenChange={onOpenChange}
      title="Import a month-end trial balance"
      description="Fiscal year-to-date trial balance at a month end. Columns: Account, Type, Debit, Credit. Debits must equal credits."
      footer={
        <>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={run} loading={busy} disabled={!csv.trim()}>
            Import
          </Button>
        </>
      }
    >
      {err && (
        <Alert tone="bad">
          {err}
          {details.length > 0 && (
            <ul className="mt-1 list-disc pl-4 text-xs">
              {details.map((d) => (
                <li key={d}>{d}</li>
              ))}
            </ul>
          )}
        </Alert>
      )}
      <Field label="Month end">
        <Input
          type="date"
          value={periodEnd}
          onChange={(e) => setPeriodEnd(e.target.value)}
        />
      </Field>
      <Field label="CSV file">
        <Input
          type="file"
          accept=".csv,text/csv"
          onChange={async (e) => {
            const f = e.target.files?.[0];
            if (f) setCsv(await f.text());
          }}
        />
      </Field>
      <Field
        label="Or paste CSV"
        hint="Type must be a QuickBooks account type (Bank, Income, Expense, ...) for new accounts."
      >
        <textarea
          className="block h-40 w-full rounded-md border border-slate-300 p-2 font-mono text-xs"
          value={csv}
          onChange={(e) => setCsv(e.target.value)}
          placeholder={
            "Account,Type,Debit,Credit\nOperating Checking,Bank,50000,\nSales,Income,,20000"
          }
        />
      </Field>
    </Modal>
  );
}
