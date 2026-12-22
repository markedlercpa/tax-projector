"use client";

import { Play, Save } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { usePlan } from "@/components/plan/PlanContext";
import {
  Alert,
  Badge,
  Button,
  Card,
  Field,
  Input,
  Select,
  Spinner,
  Stat,
} from "@/components/ui";
import { get, post, put } from "@/lib/api";
import { dateTime, friendly, money, usd } from "@/lib/format";
import type {
  Entity,
  ExitSettings,
  GrowthRow,
  MultiYearOut,
  MultiYearSettings,
  YearSummary,
} from "@/lib/types";

const clean = (v: string) => v.replace(/[$,%\s]/g, "");
const ZERO_G: GrowthRow = { revenue_pct: "0", expense_pct: "0", wage_pct: "0" };

function fitGrowth(s: MultiYearSettings, years: number): GrowthRow[] {
  const g = s.growth.slice(0, years - 1);
  while (g.length < years - 1) g.push({ ...(g[g.length - 1] ?? ZERO_G) });
  return g;
}

export default function MultiYearPage() {
  const { base, planBase, plan, canEdit } = usePlan();
  const [data, setData] = useState<MultiYearOut | null>(null);
  const [s, setS] = useState<MultiYearSettings | null>(null);
  const [entities, setEntities] = useState<Entity[]>([]);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [running, setRunning] = useState(false);
  const [dirty, setDirty] = useState(false);

  useEffect(() => {
    Promise.all([
      get<MultiYearOut>(`${planBase}/multiyear`),
      get<Entity[]>(`${base}/entities`),
    ])
      .then(([d, e]) => {
        setData(d);
        setS({
          ...d.settings,
          growth: fitGrowth(d.settings, d.settings.years),
        });
        setEntities(e);
      })
      .catch((e) => setError(friendly(e)));
  }, [base, planBase]);

  const sellable = entities;

  if (error && !s) return <Alert tone="bad">{error}</Alert>;
  if (!s || !data) return <Spinner />;

  const update = (next: MultiYearSettings) => {
    setS(next);
    setDirty(true);
  };
  const years = Array.from({ length: s.years }, (_, k) => plan.tax_year + k);
  const ex: ExitSettings = s.exit ?? {
    enabled: false,
    year: plan.tax_year + s.years - 1,
    entity_id: sellable[0]?.id ?? "",
    kind: "stock",
    price: "0",
    selling_costs: "0",
    equipment_value: null,
    real_property_value: null,
    other_asset_basis: "0",
    apply_qsbs: false,
  };
  const setEx = (patch: Partial<ExitSettings>) =>
    update({ ...s, exit: { ...ex, ...patch } });
  const exEntity = entities.find((e) => e.id === ex.entity_id);

  function payload(): MultiYearSettings {
    const money0 = (v: string | null) =>
      v === null || clean(v) === "" ? null : clean(v);
    return {
      ...s!,
      growth: s!.growth.map((g) => ({
        revenue_pct: clean(g.revenue_pct) || "0",
        expense_pct: clean(g.expense_pct) || "0",
        wage_pct: clean(g.wage_pct) || "0",
      })),
      rate_index_pct: clean(s!.rate_index_pct) || "0",
      exit: s!.exit
        ? {
            ...ex,
            price: clean(ex.price) || "0",
            selling_costs: clean(ex.selling_costs) || "0",
            other_asset_basis: clean(ex.other_asset_basis) || "0",
            equipment_value: money0(ex.equipment_value),
            real_property_value: money0(ex.real_property_value),
            apply_qsbs:
              ex.apply_qsbs &&
              exEntity?.return_form === "1120" &&
              ex.kind === "stock",
          }
        : null,
    };
  }

  async function save(): Promise<boolean> {
    setSaving(true);
    setError("");
    try {
      const d = await put<MultiYearOut>(`${planBase}/multiyear`, payload());
      setData(d);
      setDirty(false);
      return true;
    } catch (e) {
      setError(friendly(e));
      return false;
    } finally {
      setSaving(false);
    }
  }

  async function run() {
    if (dirty && !(await save())) return;
    setRunning(true);
    setError("");
    try {
      setData(await post<MultiYearOut>(`${planBase}/multiyear/run`));
      toast.success("Projection updated");
    } catch (e) {
      setError(friendly(e));
    } finally {
      setRunning(false);
    }
  }

  const res = data.result;

  return (
    <>
      <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">
            Multi-year projection
          </h1>
          <p className="mt-0.5 text-sm text-slate-500">
            Rolls the current plan forward {s.years} years with growth
            assumptions, basis and depreciation carried year to year, and an
            optional exit in one year.
          </p>
        </div>
        {canEdit && (
          <div className="flex gap-2">
            <Button
              variant="secondary"
              icon={<Save className="h-4 w-4" />}
              loading={saving}
              disabled={!dirty}
              onClick={() => void save()}
            >
              Save settings
            </Button>
            <Button
              icon={<Play className="h-4 w-4" />}
              loading={running}
              onClick={() => void run()}
            >
              Run projection
            </Button>
          </div>
        )}
      </div>
      {error && <Alert tone="bad">{error}</Alert>}
      <div className="space-y-5">
        <Card
          title="Assumptions"
          description="Growth applies to every entity, starting the year after the plan year. Revenue grows income lines; expenses grow every other line except depreciation; wages grow W-2 pay."
        >
          <div className="mb-4 grid gap-4 sm:grid-cols-3">
            <Field label="Years" htmlFor="my-years">
              <Select
                id="my-years"
                value={s.years}
                disabled={!canEdit}
                onChange={(e) => {
                  const n = Number(e.target.value);
                  update({ ...s, years: n, growth: fitGrowth(s, n) });
                }}
              >
                {[2, 3, 4, 5, 6, 7, 8, 9, 10].map((n) => (
                  <option key={n} value={n}>
                    {n} years ({plan.tax_year} to {plan.tax_year + n - 1})
                  </option>
                ))}
              </Select>
            </Field>
            <Field
              label="Bracket and threshold index %"
              htmlFor="my-idx"
              hint="Future years reuse the latest rate table. 0 holds brackets flat; enter an inflation estimate to index them."
            >
              <Input
                id="my-idx"
                inputMode="decimal"
                disabled={!canEdit}
                value={s.rate_index_pct}
                onChange={(e) =>
                  update({ ...s, rate_index_pct: e.target.value })
                }
              />
            </Field>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-3 py-2">Growth %</th>
                  {years.slice(1).map((y) => (
                    <th key={y} className="px-3 py-2">
                      {y}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {(
                  [
                    ["Revenue", "revenue_pct"],
                    ["Expenses", "expense_pct"],
                    ["W-2 wages", "wage_pct"],
                  ] as const
                ).map(([label, k]) => (
                  <tr key={k}>
                    <td className="px-3 py-1.5">{label}</td>
                    {s.growth.map((g, i) => (
                      <td key={i} className="px-3 py-1.5">
                        <Input
                          aria-label={`${label} growth ${years[i + 1]}`}
                          inputMode="decimal"
                          className="w-20"
                          disabled={!canEdit}
                          value={g[k]}
                          onChange={(e) =>
                            update({
                              ...s,
                              growth: s.growth.map((x, j) =>
                                j === i ? { ...x, [k]: e.target.value } : x,
                              ),
                            })
                          }
                        />
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>

        <Card
          title="Exit"
          description="Model a sale of one entity in one year. The entity stops after the sale; its owners pay tax on the gain that year."
          actions={
            <label className="flex items-center gap-2 text-sm font-medium">
              <input
                type="checkbox"
                checked={ex.enabled}
                disabled={!canEdit || entities.length === 0}
                onChange={(e) => setEx({ enabled: e.target.checked })}
              />
              Include an exit
            </label>
          }
        >
          {ex.enabled ? (
            <div className="grid gap-4 sm:grid-cols-3">
              <Field label="Entity sold" htmlFor="ex-ent">
                <Select
                  id="ex-ent"
                  value={ex.entity_id}
                  disabled={!canEdit}
                  onChange={(e) => setEx({ entity_id: e.target.value })}
                >
                  {sellable.map((e) => (
                    <option key={e.id} value={e.id}>
                      {e.legal_name} ({e.return_form})
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Year of sale" htmlFor="ex-year">
                <Select
                  id="ex-year"
                  value={ex.year}
                  disabled={!canEdit}
                  onChange={(e) => setEx({ year: Number(e.target.value) })}
                >
                  {years.map((y) => (
                    <option key={y}>{y}</option>
                  ))}
                </Select>
              </Field>
              <Field
                label="Deal type"
                htmlFor="ex-kind"
                hint={
                  exEntity &&
                  ["Schedule C", "Disregarded"].includes(exEntity.return_form)
                    ? "A sole proprietorship or single-member LLC sale is an asset sale."
                    : undefined
                }
              >
                <Select
                  id="ex-kind"
                  value={ex.kind}
                  disabled={!canEdit}
                  onChange={(e) =>
                    setEx({ kind: e.target.value as "asset" | "stock" })
                  }
                >
                  <option value="stock">Stock or interest sale</option>
                  <option value="asset">Asset sale</option>
                </Select>
              </Field>
              <Field label="Purchase price" htmlFor="ex-price">
                <Input
                  id="ex-price"
                  inputMode="decimal"
                  disabled={!canEdit}
                  value={ex.price}
                  onChange={(e) => setEx({ price: e.target.value })}
                />
              </Field>
              <Field label="Selling costs" htmlFor="ex-cost">
                <Input
                  id="ex-cost"
                  inputMode="decimal"
                  disabled={!canEdit}
                  value={ex.selling_costs}
                  onChange={(e) => setEx({ selling_costs: e.target.value })}
                />
              </Field>
              <Field
                label="Other asset basis sold"
                htmlFor="ex-oab"
                hint="Working capital, inventory and other non-register assets"
              >
                <Input
                  id="ex-oab"
                  inputMode="decimal"
                  disabled={!canEdit}
                  value={ex.other_asset_basis}
                  onChange={(e) => setEx({ other_asset_basis: e.target.value })}
                />
              </Field>
              {ex.kind === "asset" || exEntity?.return_form === "1065" ? (
                <>
                  <Field
                    label="Value of equipment and intangibles"
                    htmlFor="ex-eq"
                    hint="Blank uses tax basis (no recapture)"
                  >
                    <Input
                      id="ex-eq"
                      inputMode="decimal"
                      disabled={!canEdit}
                      value={ex.equipment_value ?? ""}
                      onChange={(e) =>
                        setEx({ equipment_value: e.target.value })
                      }
                    />
                  </Field>
                  <Field
                    label="Value of real property"
                    htmlFor="ex-re"
                    hint="Blank uses tax basis"
                  >
                    <Input
                      id="ex-re"
                      inputMode="decimal"
                      disabled={!canEdit}
                      value={ex.real_property_value ?? ""}
                      onChange={(e) =>
                        setEx({ real_property_value: e.target.value })
                      }
                    />
                  </Field>
                </>
              ) : null}
              {exEntity?.return_form === "1120" && ex.kind === "stock" && (
                <label className="flex items-start gap-2 text-sm sm:col-span-3">
                  <input
                    type="checkbox"
                    className="mt-1"
                    checked={ex.apply_qsbs}
                    disabled={!canEdit}
                    onChange={(e) => setEx({ apply_qsbs: e.target.checked })}
                  />
                  <span>
                    Apply the Sec. 1202 QSBS exclusion. Check only after a
                    partner confirms the stock qualifies (original issue, active
                    business, gross assets test). Holding period comes from the
                    planning inputs.
                  </span>
                </label>
              )}
            </div>
          ) : (
            <p className="text-sm text-slate-500">
              No exit. Every entity runs through all {s.years} years.
            </p>
          )}
        </Card>

        {dirty && (
          <Alert tone="info">
            Settings changed. Run the projection to update the results.
          </Alert>
        )}
        {res ? (
          <Results res={res} />
        ) : (
          <Alert tone="info">Run the projection to see results.</Alert>
        )}
      </div>
    </>
  );
}

function Results({ res }: { res: NonNullable<MultiYearOut["result"]> }) {
  const ex = res.exit;
  const diff = Number(res.total_tax) - Number(res.baseline_total_tax);
  const ents = Array.from(
    new Map(
      res.years.flatMap((y) =>
        y.entities.map((e) => [e.entity_id, e.name] as const),
      ),
    ).entries(),
  );
  const tps = Array.from(
    new Set(res.years.flatMap((y) => y.taxpayers.map((t) => t.taxpayer_id))),
  );
  const row = (
    label: string,
    f: (y: YearSummary) => string | null | undefined,
    strong = false,
  ) => (
    <tr className={strong ? "bg-slate-50 font-medium" : ""}>
      <td className="px-4 py-2">{label}</td>
      {res.years.map((y) => (
        <td key={y.tax_year} className="px-4 py-2 text-right tabular-nums">
          {money(f(y) ?? "")}
        </td>
      ))}
    </tr>
  );
  const flags = Array.from(new Set(res.years.flatMap((y) => y.flags)));

  return (
    <>
      {!res.rates_verified && (
        <Alert tone="warn" title="Rates unverified">
          The rate table has rows not yet verified by a reviewer. Treat every
          number as a draft.
        </Alert>
      )}
      <div className="grid gap-4 sm:grid-cols-3">
        <Stat
          label={`Total tax, ${res.years.length} years`}
          value={usd(res.total_tax)}
          emphasis
        />
        {ex ? (
          <>
            <Stat
              label="Without the exit"
              value={usd(res.baseline_total_tax)}
            />
            <Stat
              label="Tax on the exit (owners and entity)"
              value={usd(ex.tax_on_exit)}
              hint={`Change in ${res.years.length}-year total: ${usd(diff)}`}
            />
          </>
        ) : (
          <Stat
            label="Average per year"
            value={usd(Number(res.total_tax) / Math.max(res.years.length, 1))}
          />
        )}
      </div>
      <Card
        title="Tax by year"
        description={`Run ${dateTime(res.computed_at)}.`}
        padded={false}
      >
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-4 py-2" />
                {res.years.map((y) => (
                  <th key={y.tax_year} className="px-4 py-2 text-right">
                    {y.tax_year}
                    {ex?.year === y.tax_year && (
                      <span className="ml-1">
                        <Badge tone="warn">Exit</Badge>
                      </span>
                    )}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {ents.map(([id, name]) => (
                <tr key={id}>
                  <td className="px-4 py-2 text-slate-600">
                    {name}: taxable income
                  </td>
                  {res.years.map((y) => {
                    const e = y.entities.find((x) => x.entity_id === id);
                    return (
                      <td
                        key={y.tax_year}
                        className="px-4 py-2 text-right tabular-nums"
                      >
                        {e ? (
                          money(e.ordinary_business_income)
                        ) : (
                          <span className="text-slate-400">Sold</span>
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
              {tps.map((tid) => (
                <tr key={tid}>
                  <td className="px-4 py-2 text-slate-600">
                    {res.names[tid] ?? "Taxpayer"}: AGI
                  </td>
                  {res.years.map((y) => (
                    <td
                      key={y.tax_year}
                      className="px-4 py-2 text-right tabular-nums"
                    >
                      {money(
                        y.taxpayers.find((t) => t.taxpayer_id === tid)?.agi ??
                          "",
                      )}
                    </td>
                  ))}
                </tr>
              ))}
              {row("Individual federal tax", (y) => y.individual_federal_tax)}
              {row("Individual state tax", (y) => y.individual_state_tax)}
              {row("Corporate federal tax", (y) => y.corporate_federal_tax)}
              {row("Entity state tax", (y) => y.entity_state_tax)}
              {row("Total tax", (y) => y.total_tax, true)}
              {ex && (
                <tr>
                  <td className="px-4 py-2 text-slate-600">
                    Total tax without the exit
                  </td>
                  {res.baseline.map((y) => (
                    <td
                      key={y.tax_year}
                      className="px-4 py-2 text-right tabular-nums text-slate-600"
                    >
                      {money(y.total_tax)}
                    </td>
                  ))}
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Card>
      {ex && (
        <Card
          title={`Exit: ${ex.entity_name}, ${ex.kind === "asset" ? "asset" : "stock or interest"} sale in ${ex.year}`}
          padded={false}
        >
          <div className="grid gap-0 lg:grid-cols-2">
            <table className="w-full text-sm">
              <tbody className="divide-y divide-slate-100">
                {ex.lines.map((l) => (
                  <tr key={l.label}>
                    <td className="px-4 py-2">{l.label}</td>
                    <td className="px-4 py-2 text-right tabular-nums">
                      {money(l.value)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="overflow-x-auto border-t border-slate-100 lg:border-l lg:border-t-0">
              <table className="w-full text-sm">
                <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="px-4 py-2">Owner</th>
                    <th className="px-4 py-2 text-right">Proceeds</th>
                    <th className="px-4 py-2 text-right">Basis</th>
                    <th className="px-4 py-2 text-right">Ordinary</th>
                    <th className="px-4 py-2 text-right">Capital</th>
                    <th className="px-4 py-2 text-right">Tax</th>
                    <th className="px-4 py-2 text-right">After tax</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {ex.owners.map((o) => (
                    <tr key={o.taxpayer_id}>
                      <td className="px-4 py-2">
                        {o.name}{" "}
                        <span className="text-xs text-slate-500">{o.pct}%</span>
                        {Number(o.qsbs_excluded) > 0 && (
                          <span className="block text-xs text-emerald-700">
                            QSBS excluded {money(o.qsbs_excluded)}
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-2 text-right tabular-nums">
                        {money(o.proceeds)}
                      </td>
                      <td className="px-4 py-2 text-right tabular-nums">
                        {money(o.basis)}
                      </td>
                      <td className="px-4 py-2 text-right tabular-nums">
                        {money(o.ordinary_gain)}
                      </td>
                      <td className="px-4 py-2 text-right tabular-nums">
                        {money(o.capital_gain)}
                      </td>
                      <td className="px-4 py-2 text-right tabular-nums">
                        {money(o.tax_on_exit)}
                      </td>
                      <td className="px-4 py-2 text-right font-medium tabular-nums">
                        {money(o.after_tax)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {Number(ex.outside_pct) > 0 && (
                <p className="px-4 py-2 text-xs text-slate-500">
                  {ex.outside_pct}% is held by outside owners and is not
                  modeled.
                </p>
              )}
            </div>
          </div>
          {ex.flags.length > 0 && (
            <ul className="list-disc space-y-1 border-t border-slate-100 py-3 pl-9 pr-4 text-xs text-amber-700">
              {ex.flags.map((f) => (
                <li key={f}>{f}</li>
              ))}
            </ul>
          )}
        </Card>
      )}
      {(res.notes.length > 0 || flags.length > 0) && (
        <Card title="Assumptions and review points">
          <ul className="list-disc space-y-1 pl-5 text-sm text-slate-600">
            {res.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
            {flags.map((f) => (
              <li key={f} className="text-amber-700">
                {f}
              </li>
            ))}
          </ul>
          <p className="mt-3 text-xs text-slate-500">
            Planning estimate under the stated assumptions. A team member
            reviews every number before it goes to a client.
          </p>
        </Card>
      )}
    </>
  );
}
