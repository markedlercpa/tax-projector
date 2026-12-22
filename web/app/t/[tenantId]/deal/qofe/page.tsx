"use client";

import { Camera, Plus, Trash2 } from "lucide-react";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import ClientHeader from "@/components/client/ClientHeader";
import { useDeal } from "@/components/deal/useDeal";
import {
  Alert,
  Badge,
  Button,
  Card,
  Field,
  Input,
  Modal,
  Select,
  Spinner,
  Stat,
} from "@/components/ui";
import { del, get, patch, post } from "@/lib/api";
import { type QofeView, lastMonthEnd, monthLabel } from "@/lib/finance";
import { dateTime, friendly, money, usd } from "@/lib/format";
import type { Deal } from "@/lib/types";

type DealQofe = Omit<QofeView, "adjustments"> & {
  adjustments: (QofeView["adjustments"][number] & {
    source: "company" | "deal";
  })[];
  nwc: {
    peg_method: string;
    peg: string | null;
    closing_nwc: string | null;
    collar: string;
    adjustment: string | null;
    difference?: string;
  };
  terms: Record<string, string>;
};
type Snapshot = {
  id: string;
  label: string;
  created_at: string;
  created_by: string;
  data: DealQofe & { stage: string };
};

const TERMS: [string, string, string][] = [
  ["price", "Headline price", "Enterprise value in the LOI"],
  ["seller_note", "Seller note", "Paid over time by the buyer"],
  ["earnout", "Earnout", "Contingent; shown at full value"],
  ["rollover", "Rollover equity", "Seller equity in the new company"],
  ["escrow", "Escrow or holdback", "Withheld at close"],
  ["debt_payoff", "Debt paid off at close", ""],
  ["transaction_costs", "Transaction costs", "Banker, legal, QofE"],
];
const VAL: [string, string][] = [
  ["multiple_low", "Multiple, low"],
  ["multiple_base", "Multiple, base"],
  ["multiple_high", "Multiple, high"],
];
const DSCR: [string, string][] = [
  ["loan_amount", "Acquisition loan"],
  ["loan_rate_pct", "Interest rate %"],
  ["loan_years", "Term (years)"],
  ["capex", "Maintenance capex (annual)"],
  ["replacement_salary", "Replacement salary for the owner"],
  ["threshold", "Lender minimum DSCR"],
];

export default function DealQofePage() {
  const { tenantId } = useParams<{ tenantId: string }>();
  const { base, deal, setDeal, ws, error, canEdit } = useDeal(tenantId);
  const [q, setQ] = useState<DealQofe | null>(null);
  const [snaps, setSnaps] = useState<Snapshot[]>([]);
  const [terms, setTerms] = useState<Record<string, string>>({});
  const [nwc, setNwc] = useState<Record<string, string>>({});
  const [val, setVal] = useState<Record<string, string>>({});
  const [dscr, setDscr] = useState<Record<string, string>>({});
  const [adjOpen, setAdjOpen] = useState(false);
  const [adj, setAdj] = useState({
    period_end: lastMonthEnd(),
    category: "nonrecurring",
    label: "",
    amount: "",
    support: "",
  });
  const [snapView, setSnapView] = useState<Snapshot | null>(null);

  const load = useCallback(async () => {
    try {
      const [a, s] = await Promise.all([
        get<DealQofe>(`${base}/deal/qofe`),
        get<Snapshot[]>(`${base}/deal/snapshots`),
      ]);
      setQ(a);
      setSnaps(s);
    } catch (e) {
      toast.error(friendly(e));
    }
  }, [base]);
  useEffect(() => {
    void load();
  }, [load]);
  useEffect(() => {
    if (!deal) return;
    setTerms(deal.terms);
    setNwc({ peg_method: "ttm_average", ...deal.nwc });
    setVal(deal.valuation_inputs);
    setDscr(deal.dscr_inputs);
  }, [deal]);

  async function save(body: Record<string, unknown>) {
    try {
      setDeal(await patch<Deal>(`${base}/deal`, body));
      await load();
      toast.success("Saved.");
    } catch (e) {
      toast.error(friendly(e));
    }
  }
  async function addAdj(e: React.FormEvent) {
    e.preventDefault();
    try {
      await post(`${base}/deal/adjustments`, adj);
      setAdjOpen(false);
      setAdj({ ...adj, label: "", amount: "", support: "" });
      await load();
    } catch (err) {
      toast.error(friendly(err));
    }
  }
  async function removeAdj(id: string) {
    try {
      await del(`${base}/deal/adjustments/${id}`);
      await load();
    } catch (e) {
      toast.error(friendly(e));
    }
  }
  async function snapshot() {
    const label = window.prompt("Snapshot label", "LOI");
    if (label === null) return;
    try {
      await post(`${base}/deal/snapshots`, { label });
      await load();
      toast.success("Snapshot saved.");
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  const r = q?.result;
  return (
    <>
      <ClientHeader tenantId={tenantId} name={ws?.name} />
      <main className="mx-auto max-w-6xl space-y-6 px-4 py-8 sm:px-6">
        {error && <Alert tone="bad">{error}</Alert>}
        {(!q || !deal) && !error && <Spinner />}
        {q && deal && (
          <>
            <Alert tone="warn">{q.note}</Alert>
            {!deal.target && (
              <Alert tone="info">
                Set the target on the Overview tab to run the QofE.
              </Alert>
            )}
            {deal.target && !r && (
              <Alert tone="info">
                Load the target&apos;s monthly books under Target books to run
                the QofE.
              </Alert>
            )}
            <div className="grid gap-4 sm:grid-cols-4">
              <Stat label="TTM revenue" value={usd(r?.ttm_revenue)} />
              <Stat
                label="TTM reported EBITDA"
                value={usd(r?.ttm_reported_ebitda)}
              />
              <Stat
                label="TTM adjusted EBITDA"
                value={usd(r?.ttm_adjusted_ebitda)}
                emphasis
              />
              <Stat
                label="Cash to seller at close"
                value={usd(q.terms.cash_to_seller_at_close)}
              />
            </div>

            <Card
              title="EBITDA adjustments"
              description="The company's own adjustments carry in. Diligence adjustments added here stay with this deal."
              actions={
                canEdit && (
                  <Button
                    size="sm"
                    icon={<Plus className="h-4 w-4" />}
                    onClick={() => setAdjOpen(true)}
                  >
                    Diligence adjustment
                  </Button>
                )
              }
              padded={false}
            >
              <table className="w-full text-sm">
                <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
                  <tr>
                    <th className="px-5 py-2">Month</th>
                    <th className="px-3 py-2">Category</th>
                    <th className="px-3 py-2">Adjustment</th>
                    <th className="px-3 py-2">Source</th>
                    <th className="px-3 py-2 text-right">Amount</th>
                    <th className="w-10" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {q.adjustments.map((a) => (
                    <tr key={a.id}>
                      <td className="px-5 py-2">{monthLabel(a.period_end)}</td>
                      <td className="px-3 py-2">
                        {q.categories[a.category] ?? a.category}
                      </td>
                      <td className="px-3 py-2">{a.label}</td>
                      <td className="px-3 py-2">
                        <Badge tone={a.source === "deal" ? "brand" : "neutral"}>
                          {a.source === "deal" ? "Deal" : "Company"}
                        </Badge>
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {money(a.amount)}
                      </td>
                      <td className="px-2">
                        {canEdit && a.source === "deal" && (
                          <button
                            aria-label="Delete adjustment"
                            onClick={() => void removeAdj(a.id)}
                            className="text-slate-400 hover:text-rose-600"
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                  {q.adjustments.length === 0 && (
                    <tr>
                      <td colSpan={6} className="px-5 py-4 text-slate-500">
                        No adjustments yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </Card>

            <div className="grid gap-6 lg:grid-cols-2">
              <Card
                title="Deal terms"
                actions={
                  canEdit && (
                    <Button size="sm" onClick={() => void save({ terms })}>
                      Save
                    </Button>
                  )
                }
              >
                <div className="grid gap-3 sm:grid-cols-2">
                  {TERMS.map(([k, label, hint]) => (
                    <Field key={k} label={label} hint={hint} htmlFor={`t-${k}`}>
                      <Input
                        id={`t-${k}`}
                        inputMode="decimal"
                        disabled={!canEdit}
                        value={terms[k] ?? ""}
                        onChange={(e) =>
                          setTerms({ ...terms, [k]: e.target.value })
                        }
                      />
                    </Field>
                  ))}
                </div>
                <dl className="mt-4 space-y-1 border-t border-slate-100 pt-3 text-sm">
                  {[
                    ["Headline price", q.terms.price],
                    [
                      "Less seller note, earnout and rollover",
                      `-${q.terms.deferred_consideration}`,
                    ],
                    ["NWC adjustment", q.terms.nwc_adjustment],
                    ["Less debt paid off", `-${q.terms.debt_payoff}`],
                    ["Less transaction costs", `-${q.terms.transaction_costs}`],
                    ["Less escrow", `-${q.terms.escrow}`],
                  ].map(([l, v]) => (
                    <div key={l} className="flex justify-between">
                      <dt className="text-slate-600">{l}</dt>
                      <dd className="tabular-nums">{money(v)}</dd>
                    </div>
                  ))}
                  <div className="flex justify-between border-t border-slate-200 pt-1 font-semibold">
                    <dt>Cash to seller at close</dt>
                    <dd className="tabular-nums">
                      {usd(q.terms.cash_to_seller_at_close)}
                    </dd>
                  </div>
                </dl>
              </Card>

              <Card
                title="Net working capital peg and true-up"
                actions={
                  canEdit && (
                    <Button size="sm" onClick={() => void save({ nwc })}>
                      Save
                    </Button>
                  )
                }
              >
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field label="Peg" htmlFor="pm">
                    <Select
                      id="pm"
                      disabled={!canEdit}
                      value={nwc.peg_method ?? "ttm_average"}
                      onChange={(e) =>
                        setNwc({ ...nwc, peg_method: e.target.value })
                      }
                    >
                      <option value="ttm_average">
                        Trailing 12-month average
                      </option>
                      <option value="manual">Negotiated amount</option>
                    </Select>
                  </Field>
                  {nwc.peg_method === "manual" && (
                    <Field label="Negotiated peg" htmlFor="pg">
                      <Input
                        id="pg"
                        inputMode="decimal"
                        disabled={!canEdit}
                        value={nwc.peg ?? ""}
                        onChange={(e) =>
                          setNwc({ ...nwc, peg: e.target.value })
                        }
                      />
                    </Field>
                  )}
                  <Field label="Closing NWC (estimate or final)" htmlFor="cn">
                    <Input
                      id="cn"
                      inputMode="decimal"
                      disabled={!canEdit}
                      value={nwc.closing_nwc ?? ""}
                      onChange={(e) =>
                        setNwc({ ...nwc, closing_nwc: e.target.value })
                      }
                    />
                  </Field>
                  <Field
                    label="Collar"
                    hint="No adjustment inside this band"
                    htmlFor="cl"
                  >
                    <Input
                      id="cl"
                      inputMode="decimal"
                      disabled={!canEdit}
                      value={nwc.collar ?? ""}
                      onChange={(e) =>
                        setNwc({ ...nwc, collar: e.target.value })
                      }
                    />
                  </Field>
                </div>
                <dl className="mt-4 space-y-1 border-t border-slate-100 pt-3 text-sm">
                  <div className="flex justify-between">
                    <dt className="text-slate-600">Peg</dt>
                    <dd className="tabular-nums">
                      {q.nwc.peg
                        ? money(q.nwc.peg)
                        : "Needs 12 months of books or a negotiated peg"}
                    </dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-slate-600">Closing NWC</dt>
                    <dd className="tabular-nums">
                      {q.nwc.closing_nwc
                        ? money(q.nwc.closing_nwc)
                        : "Not entered"}
                    </dd>
                  </div>
                  <div className="flex justify-between border-t border-slate-200 pt-1 font-semibold">
                    <dt>Purchase price adjustment</dt>
                    <dd className="tabular-nums">
                      {q.nwc.adjustment ? usd(q.nwc.adjustment) : "Not yet"}
                    </dd>
                  </div>
                </dl>
              </Card>
            </div>

            <div className="grid gap-6 lg:grid-cols-2">
              <Card
                title="Valuation"
                actions={
                  canEdit && (
                    <Button
                      size="sm"
                      onClick={() => void save({ valuation_inputs: val })}
                    >
                      Save
                    </Button>
                  )
                }
              >
                <div className="grid gap-3 sm:grid-cols-3">
                  {VAL.map(([k, l]) => (
                    <Field key={k} label={l} htmlFor={`v-${k}`}>
                      <Input
                        id={`v-${k}`}
                        inputMode="decimal"
                        disabled={!canEdit}
                        value={val[k] ?? ""}
                        onChange={(e) =>
                          setVal({ ...val, [k]: e.target.value })
                        }
                      />
                    </Field>
                  ))}
                </div>
                {q.valuation && (
                  <table className="mt-4 w-full text-sm">
                    <thead className="text-left text-xs uppercase text-slate-500">
                      <tr>
                        <th className="py-1">Case</th>
                        <th className="py-1 text-right">Multiple</th>
                        <th className="py-1 text-right">Enterprise value</th>
                        <th className="py-1 text-right">Equity value</th>
                      </tr>
                    </thead>
                    <tbody>
                      {Object.entries(q.valuation.cases).map(([k, c]) => (
                        <tr key={k} className="border-t border-slate-100">
                          <td className="py-1 capitalize">{k}</td>
                          <td className="py-1 text-right tabular-nums">
                            {c.multiple}x
                          </td>
                          <td className="py-1 text-right tabular-nums">
                            {money(c.enterprise_value)}
                          </td>
                          <td className="py-1 text-right tabular-nums">
                            {money(c.equity_value)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </Card>
              <Card
                title="Debt service coverage"
                actions={
                  canEdit && (
                    <Button
                      size="sm"
                      onClick={() => void save({ dscr_inputs: dscr })}
                    >
                      Save
                    </Button>
                  )
                }
              >
                <div className="grid gap-3 sm:grid-cols-2">
                  {DSCR.map(([k, l]) => (
                    <Field key={k} label={l} htmlFor={`s-${k}`}>
                      <Input
                        id={`s-${k}`}
                        inputMode="decimal"
                        disabled={!canEdit}
                        value={dscr[k] ?? ""}
                        onChange={(e) =>
                          setDscr({ ...dscr, [k]: e.target.value })
                        }
                      />
                    </Field>
                  ))}
                </div>
                {q.dscr && (
                  <p className="mt-4 text-sm">
                    DSCR:{" "}
                    <span className="font-semibold tabular-nums">
                      {String(q.dscr.dscr ?? "Not enough inputs")}
                    </span>
                  </p>
                )}
              </Card>
            </div>

            <Card
              title="Snapshots"
              description="Freeze the QofE, NWC and terms at a point in the deal, such as the LOI or a bring-down before close."
              actions={
                canEdit && (
                  <Button
                    size="sm"
                    variant="secondary"
                    icon={<Camera className="h-4 w-4" />}
                    onClick={() => void snapshot()}
                  >
                    Take snapshot
                  </Button>
                )
              }
              padded={false}
            >
              <ul className="divide-y divide-slate-100">
                {snaps.map((s) => (
                  <li
                    key={s.id}
                    className="flex items-center gap-3 px-5 py-3 text-sm"
                  >
                    <button
                      className="flex-1 text-left font-medium hover:underline"
                      onClick={() => setSnapView(s)}
                    >
                      {s.label}
                    </button>
                    <span className="text-slate-500">
                      {dateTime(s.created_at)}
                    </span>
                    <span className="tabular-nums">
                      {usd(s.data.result?.ttm_adjusted_ebitda)}
                    </span>
                    {canEdit && (
                      <button
                        aria-label={`Delete ${s.label}`}
                        className="text-slate-400 hover:text-rose-600"
                        onClick={() =>
                          void del(`${base}/deal/snapshots/${s.id}`).then(load)
                        }
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    )}
                  </li>
                ))}
                {snaps.length === 0 && (
                  <li className="px-5 py-3 text-sm text-slate-500">
                    No snapshots yet.
                  </li>
                )}
              </ul>
            </Card>
          </>
        )}
      </main>

      <Modal
        open={adjOpen}
        onOpenChange={setAdjOpen}
        title="Diligence adjustment"
        description="Positive amounts increase EBITDA."
        footer={
          <>
            <Button variant="secondary" onClick={() => setAdjOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" form="adj-form">
              Add
            </Button>
          </>
        }
      >
        <form
          id="adj-form"
          onSubmit={addAdj}
          className="grid gap-3 sm:grid-cols-2"
        >
          <Field label="Month end" htmlFor="ape">
            <Input
              id="ape"
              type="date"
              required
              value={adj.period_end}
              onChange={(e) => setAdj({ ...adj, period_end: e.target.value })}
            />
          </Field>
          <Field label="Category" htmlFor="acat">
            <Select
              id="acat"
              value={adj.category}
              onChange={(e) => setAdj({ ...adj, category: e.target.value })}
            >
              {Object.entries(q?.categories ?? {}).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Description" htmlFor="alab">
            <Input
              id="alab"
              required
              value={adj.label}
              onChange={(e) => setAdj({ ...adj, label: e.target.value })}
            />
          </Field>
          <Field label="Amount" htmlFor="aamt">
            <Input
              id="aamt"
              required
              inputMode="decimal"
              value={adj.amount}
              onChange={(e) => setAdj({ ...adj, amount: e.target.value })}
            />
          </Field>
          <div className="sm:col-span-2">
            <Field
              label="Support"
              hint="Document, GL reference or management answer"
              htmlFor="asup"
            >
              <Input
                id="asup"
                value={adj.support}
                onChange={(e) => setAdj({ ...adj, support: e.target.value })}
              />
            </Field>
          </div>
        </form>
      </Modal>

      <Modal
        open={snapView !== null}
        onOpenChange={(o) => !o && setSnapView(null)}
        title={snapView?.label ?? ""}
        description={snapView ? dateTime(snapView.created_at) : ""}
      >
        {snapView && (
          <dl className="space-y-1 text-sm">
            {[
              [
                "TTM adjusted EBITDA",
                snapView.data.result?.ttm_adjusted_ebitda,
              ],
              ["Headline price", snapView.data.terms.price],
              ["NWC adjustment", snapView.data.terms.nwc_adjustment],
              [
                "Cash to seller at close",
                snapView.data.terms.cash_to_seller_at_close,
              ],
            ].map(([l, v]) => (
              <div key={String(l)} className="flex justify-between">
                <dt className="text-slate-600">{l}</dt>
                <dd className="tabular-nums">{usd(v)}</dd>
              </div>
            ))}
          </dl>
        )}
      </Modal>
    </>
  );
}
