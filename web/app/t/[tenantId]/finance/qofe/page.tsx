"use client";

import { Pencil, Plus, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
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
  Stat,
  cx,
} from "@/components/ui";
import { del, get, patch, post, put } from "@/lib/api";
import {
  type Adjustment,
  type QofeView,
  lastMonthEnd,
  monthEndOf,
  monthLabel,
} from "@/lib/finance";
import { friendly, money, usd } from "@/lib/format";

const VAL_FIELDS: [string, string, string?][] = [
  ["multiple_low", "Multiple, low"],
  ["multiple_base", "Multiple, base"],
  ["multiple_high", "Multiple, high"],
  ["debt", "Debt", "Defaults to debt on the balance sheet"],
  ["cash", "Cash", "Defaults to cash on the balance sheet"],
  ["nwc_peg", "NWC peg", "Defaults to the trailing 12-month average"],
  ["transaction_costs", "Transaction costs"],
];
const DSCR_FIELDS: [string, string, string?][] = [
  ["capex", "Maintenance capex (annual)"],
  ["cash_taxes", "Cash taxes (annual)"],
  ["distributions", "Owner distributions (annual)"],
  [
    "replacement_salary",
    "Replacement salary for the owner",
    "When the owner's pay is added back",
  ],
  [
    "existing_debt_service",
    "Existing annual debt service",
    "Defaults to trailing 12-month interest",
  ],
  ["loan_amount", "New loan amount"],
  ["loan_rate_pct", "Interest rate %"],
  ["loan_years", "Term (years)"],
  ["threshold", "Lender minimum DSCR"],
];

export default function QofePage() {
  const { eBase, overview } = useFinance();
  const o = overview!;
  const canEdit = o.can_edit;
  const [asOf, setAsOf] = useState("");
  const [q, setQ] = useState<QofeView | null>(null);
  const [adjEdit, setAdjEdit] = useState<Adjustment | "new" | null>(null);
  const [val, setVal] = useState<Record<string, string | boolean>>({});
  const [dscr, setDscr] = useState<Record<string, string>>({});
  const [confirmReq, setConfirmReq] = useState<ConfirmRequest | null>(null);

  const load = useCallback(async () => {
    try {
      const d = await get<QofeView>(
        `${eBase}/qofe${asOf ? `?as_of=${asOf}` : ""}`,
      );
      setQ(d);
      setVal({
        ebitda_basis: "ttm_adjusted",
        cash_free_debt_free: true,
        ...d.valuation_inputs,
      });
      setDscr(d.dscr_inputs);
    } catch (e) {
      toast.error(friendly(e));
    }
  }, [eBase, asOf]);
  useEffect(() => {
    void load();
  }, [load]);

  async function saveSettings() {
    const clean = (r: Record<string, string | boolean>) =>
      Object.fromEntries(
        Object.entries(r).filter(
          ([, v]) => v !== "" && v !== null && v !== undefined,
        ),
      );
    try {
      await put(`${eBase}/qofe/settings`, {
        valuation: clean(val),
        dscr: clean(dscr),
      });
      toast.success("Saved");
      await load();
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  if (!q) return <Spinner />;
  const r = q.result;
  if (!r)
    return (
      <EmptyState
        title="No months loaded"
        description="Load monthly books on the Books tab to build the rolling QofE."
      />
    );
  const months = r.months.slice(-13);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Alert tone="info">
          Rolling quality of earnings from the monthly books. Adjustments need
          support before they are relied on. Value and DSCR figures are planning
          estimates, not a valuation opinion or a lender&apos;s decision.
        </Alert>
        <Select
          value={asOf || r.as_of}
          onChange={(e) => setAsOf(e.target.value)}
          className="w-48"
          aria-label="As of"
        >
          {[...o.periods].reverse().map((p) => (
            <option key={p.period_end} value={p.period_end}>
              TTM through {monthLabel(p.period_end)}
            </option>
          ))}
        </Select>
      </div>
      {r.flags.filter((f) => !f.startsWith("Adjustments are")).length > 0 && (
        <Alert tone="warn">
          {r.flags.filter((f) => !f.startsWith("Adjustments are")).join(" ")}
        </Alert>
      )}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <Stat
          label="TTM revenue"
          value={r.ttm_revenue ? usd(r.ttm_revenue) : "n/a"}
        />
        <Stat
          label="TTM reported EBITDA"
          value={r.ttm_reported_ebitda ? usd(r.ttm_reported_ebitda) : "n/a"}
        />
        <Stat
          label="TTM adjustments"
          value={usd(
            Object.values(r.ttm_by_category).reduce((a, b) => a + Number(b), 0),
          )}
        />
        <Stat
          label="TTM adjusted EBITDA"
          value={r.ttm_adjusted_ebitda ? usd(r.ttm_adjusted_ebitda) : "n/a"}
          emphasis
        />
        <Stat
          label="NWC vs peg"
          value={r.nwc_actual ? usd(r.nwc_actual) : "n/a"}
          hint={r.nwc_peg ? `Peg ${usd(r.nwc_peg)}` : undefined}
        />
      </div>

      <Card title="Monthly EBITDA bridge" padded={false}>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1000px] text-xs tabular-nums">
            <thead>
              <tr className="border-b bg-slate-50 text-slate-500">
                <th className="sticky left-0 bg-slate-50 px-3 py-2 text-left">
                  &nbsp;
                </th>
                {months.map((m) => (
                  <th key={m.period_end} className="px-2 text-right">
                    {monthLabel(m.period_end)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              <BridgeRow label="Revenue" vals={months.map((m) => m.revenue)} />
              <BridgeRow
                label="Reported EBITDA"
                vals={months.map((m) => m.reported_ebitda)}
                bold
              />
              {Object.entries(q.categories).map(([k, label]) =>
                months.some((m) => m.adjustments[k]) ? (
                  <BridgeRow
                    key={k}
                    label={label}
                    vals={months.map((m) => m.adjustments[k] ?? "0")}
                    sub
                  />
                ) : null,
              )}
              <BridgeRow
                label="Adjusted EBITDA"
                vals={months.map((m) => m.adjusted_ebitda)}
                bold
              />
              <BridgeRow
                label="TTM adjusted EBITDA"
                vals={months.map((m) => m.ttm_adjusted_ebitda ?? "")}
              />
              <BridgeRow
                label="Net working capital"
                vals={months.map((m) => m.nwc)}
              />
            </tbody>
          </table>
        </div>
      </Card>

      <Card
        title="Adjustments register"
        description="Positive amounts add to EBITDA. Each adjustment is booked to the month it relates to."
        padded={false}
        actions={
          canEdit && (
            <Button
              size="sm"
              icon={<Plus className="h-4 w-4" />}
              onClick={() => setAdjEdit("new")}
            >
              Adjustment
            </Button>
          )
        }
      >
        {q.adjustments.length === 0 ? (
          <p className="px-5 py-4 text-sm text-slate-500">
            No adjustments. Reported EBITDA equals adjusted EBITDA.
          </p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b text-left text-xs uppercase text-slate-500">
                <th className="px-5 py-2">Month</th>
                <th>Category</th>
                <th>Adjustment</th>
                <th>Support</th>
                <th className="text-right">Amount</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {[...q.adjustments].reverse().map((a) => (
                <tr key={a.id} className="border-b border-slate-100">
                  <td className="px-5 py-2">{monthLabel(a.period_end)}</td>
                  <td>
                    <Badge>{q.categories[a.category] ?? a.category}</Badge>
                  </td>
                  <td>{a.label}</td>
                  <td
                    className="max-w-xs truncate text-slate-500"
                    title={a.support}
                  >
                    {a.support || (
                      <span className="text-amber-600">No support yet</span>
                    )}
                  </td>
                  <td className="text-right tabular-nums">{money(a.amount)}</td>
                  <td className="whitespace-nowrap pr-3 text-right">
                    {canEdit && (
                      <>
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-label="Edit adjustment"
                          onClick={() => setAdjEdit(a)}
                        >
                          <Pencil className="h-3.5 w-3.5" />
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-label="Delete adjustment"
                          onClick={() =>
                            setConfirmReq({
                              title: `Delete "${a.label}"?`,
                              body: "The adjustment is removed from the QofE.",
                              confirmLabel: "Delete",
                              run: async () => {
                                await del(`${eBase}/qofe/adjustments/${a.id}`);
                                await load();
                              },
                            })
                          }
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card
          title="Valuation calculator"
          description={`EBITDA basis ${usd(q.ebitda_basis ?? "0")}. Enterprise value is EBITDA times the multiple; equity value bridges debt, cash, NWC and costs.`}
          actions={
            canEdit && (
              <Button size="sm" onClick={() => void saveSettings()}>
                Save and recalculate
              </Button>
            )
          }
        >
          <div className="grid grid-cols-2 gap-3">
            <Field label="EBITDA basis">
              <Select
                value={String(val.ebitda_basis ?? "ttm_adjusted")}
                disabled={!canEdit}
                onChange={(e) =>
                  setVal({ ...val, ebitda_basis: e.target.value })
                }
              >
                <option value="ttm_adjusted">TTM adjusted</option>
                <option value="ttm_reported">TTM reported</option>
              </Select>
            </Field>
            <Field label="Deal basis">
              <Select
                value={val.cash_free_debt_free === false ? "no" : "yes"}
                disabled={!canEdit}
                onChange={(e) =>
                  setVal({
                    ...val,
                    cash_free_debt_free: e.target.value === "yes",
                  })
                }
              >
                <option value="yes">Cash free, debt free</option>
                <option value="no">Equity as is</option>
              </Select>
            </Field>
            {VAL_FIELDS.map(([k, label, hint]) => (
              <Field key={k} label={label} hint={hint}>
                <Input
                  value={String(val[k] ?? "")}
                  disabled={!canEdit}
                  onChange={(e) => setVal({ ...val, [k]: e.target.value })}
                />
              </Field>
            ))}
          </div>
          {q.valuation && (
            <table className="mt-4 w-full text-sm tabular-nums">
              <thead>
                <tr className="border-b text-xs uppercase text-slate-500">
                  <th className="py-2 text-left">Case</th>
                  <th className="text-right">Multiple</th>
                  <th className="text-right">Enterprise value</th>
                  <th className="text-right">Equity value</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(q.valuation.cases).map(([k, c]) => (
                  <tr
                    key={k}
                    className={cx(
                      "border-b border-slate-100",
                      k === "base" && "font-semibold",
                    )}
                  >
                    <td className="py-1.5 capitalize">{k}</td>
                    <td className="text-right">{c.multiple}x</td>
                    <td className="text-right">{usd(c.enterprise_value)}</td>
                    <td className="text-right">{usd(c.equity_value)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {q.valuation && (
            <p className="mt-2 text-xs text-slate-500">
              Debt {usd(q.valuation.debt)} · Cash {usd(q.valuation.cash)} · NWC
              adjustment {usd(q.valuation.nwc_adjustment)} · Costs{" "}
              {usd(q.valuation.transaction_costs)}
            </p>
          )}
        </Card>

        <Card
          title="Debt service coverage"
          description="Cash available for debt service divided by annual principal and interest."
          actions={
            canEdit && (
              <Button size="sm" onClick={() => void saveSettings()}>
                Save and recalculate
              </Button>
            )
          }
        >
          <div className="grid grid-cols-2 gap-3">
            {DSCR_FIELDS.map(([k, label, hint]) => (
              <Field key={k} label={label} hint={hint}>
                <Input
                  value={dscr[k] ?? ""}
                  disabled={!canEdit}
                  onChange={(e) => setDscr({ ...dscr, [k]: e.target.value })}
                />
              </Field>
            ))}
          </div>
          {q.dscr && (
            <div className="mt-4 space-y-1 text-sm tabular-nums">
              <Line label="EBITDA basis" v={String(q.dscr.ebitda_basis)} />
              <Line
                label="Cash available for debt service"
                v={String(q.dscr.cash_available)}
              />
              <Line
                label="Existing debt service"
                v={String(q.dscr.existing_debt_service)}
              />
              <Line
                label="New loan debt service"
                v={String(q.dscr.new_debt_service)}
              />
              <Line
                label="Total debt service"
                v={String(q.dscr.total_debt_service)}
                bold
              />
              <div className="flex items-center justify-between border-t pt-2">
                <span className="font-semibold">DSCR</span>
                <span className="flex items-center gap-2 text-lg font-semibold">
                  {q.dscr.dscr ? `${q.dscr.dscr}x` : "n/a"}
                  {q.dscr.meets_threshold !== null && (
                    <Badge tone={q.dscr.meets_threshold ? "good" : "bad"}>
                      {q.dscr.meets_threshold ? "Meets" : "Below"}{" "}
                      {String(q.dscr.threshold)}x
                    </Badge>
                  )}
                </span>
              </div>
              <Line
                label="Most annual debt service at the minimum"
                v={String(q.dscr.max_annual_debt_service)}
              />
              <Line label="Headroom" v={String(q.dscr.headroom)} />
            </div>
          )}
        </Card>
      </div>
      <p className="text-xs text-slate-500">{q.note}</p>

      {adjEdit && (
        <AdjustmentModal
          initial={adjEdit === "new" ? null : adjEdit}
          categories={q.categories}
          defaultMonth={r.as_of}
          onClose={() => setAdjEdit(null)}
          onSaved={() => {
            setAdjEdit(null);
            void load();
          }}
        />
      )}
      <ConfirmDialog request={confirmReq} onClose={() => setConfirmReq(null)} />
    </div>
  );
}

function Line({
  label,
  v,
  bold,
}: {
  label: string;
  v: string;
  bold?: boolean;
}) {
  return (
    <div className={cx("flex justify-between", bold && "font-semibold")}>
      <span>{label}</span>
      <span>{usd(v)}</span>
    </div>
  );
}

function BridgeRow({
  label,
  vals,
  bold,
  sub,
}: {
  label: string;
  vals: string[];
  bold?: boolean;
  sub?: boolean;
}) {
  return (
    <tr
      className={cx(
        "border-b border-slate-100",
        bold && "font-semibold",
        sub && "text-slate-500",
      )}
    >
      <td className={cx("sticky left-0 bg-white px-3 py-1.5", sub && "pl-6")}>
        {label}
      </td>
      {vals.map((v, i) => (
        <td key={i} className="px-2 text-right">
          {v === "" ? "" : money(v)}
        </td>
      ))}
    </tr>
  );
}

function AdjustmentModal({
  initial,
  categories,
  defaultMonth,
  onClose,
  onSaved,
}: {
  initial: Adjustment | null;
  categories: Record<string, string>;
  defaultMonth: string;
  onClose: () => void;
  onSaved: () => void;
}) {
  const { eBase } = useFinance();
  const [f, setF] = useState({
    period_end: initial?.period_end ?? defaultMonth ?? lastMonthEnd(),
    category: initial?.category ?? "nonrecurring",
    label: initial?.label ?? "",
    amount: initial?.amount ?? "",
    support: initial?.support ?? "",
  });
  const [err, setErr] = useState("");
  async function run() {
    setErr("");
    const body = {
      ...f,
      period_end: monthEndOf(f.period_end),
      amount: f.amount.replace(/[$,]/g, ""),
    };
    try {
      if (initial) await patch(`${eBase}/qofe/adjustments/${initial.id}`, body);
      else await post(`${eBase}/qofe/adjustments`, body);
      onSaved();
    } catch (e) {
      setErr(friendly(e));
    }
  }
  return (
    <Modal
      open
      onOpenChange={(o) => !o && onClose()}
      title={initial ? "Edit adjustment" : "Add an adjustment"}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={run} disabled={!f.label.trim() || !f.amount.trim()}>
            Save
          </Button>
        </>
      }
    >
      {err && <Alert tone="bad">{err}</Alert>}
      <div className="grid grid-cols-2 gap-3">
        <Field label="Month">
          <Input
            type="date"
            value={f.period_end}
            onChange={(e) => setF({ ...f, period_end: e.target.value })}
          />
        </Field>
        <Field label="Category">
          <Select
            value={f.category}
            onChange={(e) => setF({ ...f, category: e.target.value })}
          >
            {Object.entries(categories).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <Field label="Adjustment">
        <Input
          value={f.label}
          onChange={(e) => setF({ ...f, label: e.target.value })}
          placeholder="One-time legal settlement"
        />
      </Field>
      <Field
        label="Amount"
        hint="Positive adds to EBITDA; negative reduces it."
      >
        <Input
          value={f.amount}
          onChange={(e) => setF({ ...f, amount: e.target.value })}
        />
      </Field>
      <Field
        label="Support"
        hint="Document, GL detail or management explanation."
      >
        <textarea
          className="block h-20 w-full rounded-md border border-slate-300 p-2 text-sm"
          value={f.support}
          onChange={(e) => setF({ ...f, support: e.target.value })}
        />
      </Field>
    </Modal>
  );
}
