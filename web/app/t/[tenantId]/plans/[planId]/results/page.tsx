"use client";

import {
  GitCompare,
  ListTree,
  Play,
  RefreshCw,
  SlidersHorizontal,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { usePlan } from "@/components/plan/PlanContext";
import StepPage from "@/components/plan/StepPage";
import Trace from "@/components/Trace";
import {
  Alert,
  Button,
  ButtonLink,
  Card,
  EmptyState,
  GatedButton,
  Sheet,
  Spinner,
  Stat,
} from "@/components/ui";
import { ApiError, get, post } from "@/lib/api";
import {
  FILING_STATUS,
  dateOnly,
  dateTime,
  friendly,
  money,
  pct,
  sumCents,
  usd,
} from "@/lib/format";
import type {
  CalcRun,
  EntityResult,
  TaxpayerResult,
  TraceLine,
} from "@/lib/types";

/**
 * Runs saved by an older engine lack newer fields (flags, checks, estimates, K-1s). Fill the
 * gaps so the page renders, and report that the run is outdated.
 */
function normalize(run: CalcRun): { run: CalcRun; outdated: boolean } {
  const res = (run.results ?? {}) as CalcRun["results"];
  let outdated =
    !run.results ||
    !Array.isArray(res.taxpayers) ||
    !Array.isArray(res.entities);
  const arr = <T,>(v: T[] | undefined | null): T[] => {
    if (!Array.isArray(v)) {
      outdated = true;
      return [];
    }
    return v;
  };
  const entities = arr(res.entities).map(
    (e): EntityResult => ({
      ...e,
      flags: arr(e.flags),
      k1s: arr(e.k1s),
      trace: arr(e.trace),
      separately_stated: e.separately_stated ?? {},
    }),
  );
  const taxpayers = arr(res.taxpayers).map(
    (t): TaxpayerResult => ({
      ...t,
      flags: arr(t.flags),
      checks: arr(t.checks),
      estimates: arr(t.estimates),
      trace: arr(t.trace),
      state_return: t.state_return
        ? {
            ...t.state_return,
            flags: t.state_return.flags ?? [],
            trace: t.state_return.trace ?? [],
          }
        : null,
    }),
  );
  return {
    run: { ...run, results: { ...res, entities, taxpayers } },
    outdated,
  };
}

type Lines = {
  label: string;
  value: string;
  strong?: boolean;
  indent?: boolean;
}[];

export default function ResultsPage() {
  const { planBase, refresh, canEdit, status, plan, tenantId, planId } =
    usePlan();
  const planHref = `/t/${tenantId}/plans/${planId}`;
  const [run, setRunRaw] = useState<CalcRun | null | undefined>(undefined);
  const [outdated, setOutdated] = useState(false);
  const setRun = useCallback((r: CalcRun | null) => {
    if (!r) {
      setRunRaw(r);
      return;
    }
    const n = normalize(r);
    setRunRaw(n.run);
    setOutdated(n.outdated);
  }, []);
  const [busy, setBusy] = useState(false);
  const [trace, setTrace] = useState<{
    title: string;
    lines: TraceLine[];
  } | null>(null);

  const load = useCallback(async () => {
    try {
      setRun(await get<CalcRun>(`${planBase}/calculation`));
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) setRun(null);
      else toast.error(friendly(e));
    }
  }, [planBase, setRun]);
  useEffect(() => {
    void load();
  }, [load]);

  async function calculate() {
    setBusy(true);
    try {
      setRun(await post<CalcRun>(`${planBase}/calculate`));
      toast.success("Calculation complete.");
      await refresh();
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy(false);
    }
  }

  const stale = run && !status.calculation_current;
  const runButton = (
    <GatedButton
      reason={canEdit ? undefined : "Your role cannot run the calculation."}
      loading={busy}
      variant={run && !stale ? "secondary" : "primary"}
      icon={
        run ? <RefreshCw className="h-4 w-4" /> : <Play className="h-4 w-4" />
      }
      onClick={() => void calculate()}
    >
      {run ? "Run again" : "Run calculation"}
    </GatedButton>
  );
  const res = run?.results;

  return (
    <StepPage step="results" actions={run ? runButton : undefined}>
      {run === undefined && <Spinner />}
      {run === null && (
        <EmptyState
          icon={<Play className="h-8 w-8" />}
          title="No calculation yet"
          description="Runs each entity return in ownership order, passes K-1s up the chain and computes each owner's 1040 and state return. Add planning inputs first for estimates, retirement, itemized deductions and credits."
          action={runButton}
        />
      )}
      {run && res && (
        <>
          {outdated && (
            <Alert
              tone="warn"
              title="This run is from an older version of the app"
              action={runButton}
            >
              Some results were not saved by that version. Run the calculation
              again to see every line.
            </Alert>
          )}
          {stale && !outdated && (
            <Alert
              tone="warn"
              title="These results are out of date"
              action={runButton}
            >
              Projections, wages or ownership changed after this run.
            </Alert>
          )}
          {!run.rates_verified && (
            <Alert tone="warn" title="Rates unverified">
              A Partner has not verified the {plan.tax_year} rate table. Treat
              these figures as a draft.
            </Alert>
          )}
          <p className="text-xs text-slate-500">
            Last run {dateTime(run.created_at)}
          </p>

          <div className="flex flex-wrap gap-2">
            <ButtonLink
              variant="secondary"
              size="sm"
              href={`${planHref}/inputs`}
              icon={<SlidersHorizontal className="h-4 w-4" />}
            >
              Planning inputs
            </ButtonLink>
            <ButtonLink
              variant="secondary"
              size="sm"
              href={`${planHref}/scenarios`}
              icon={<GitCompare className="h-4 w-4" />}
            >
              Scenarios
            </ButtonLink>
          </div>

          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Stat
              label="Projected total tax"
              value={usd(res.projected_total_tax)}
              emphasis
              hint="Federal and state, entities and owners"
            />
            <Stat
              label="Federal tax"
              value={usd(res.projected_federal_tax)}
              hint={
                nonZero(res.corporate_federal_tax)
                  ? `Includes ${usd(res.corporate_federal_tax)} corporate`
                  : "Owners' Form 1040s"
              }
            />
            <Stat
              label="State tax"
              value={usd(
                sumCents([res.individual_state_tax, res.entity_state_tax]),
              )}
              hint={
                nonZero(res.entity_state_tax)
                  ? `Includes ${usd(res.entity_state_tax)} at entity level`
                  : "Owners' state returns"
              }
            />
            {res.taxpayers.slice(0, 1).map((t) => (
              <Stat
                key="mr"
                label="Marginal rate"
                value={
                  t.marginal_rate ? pct(Number(t.marginal_rate) * 100) : "n/a"
                }
                hint={`Next $1,000 of income, ${t.name}`}
              />
            ))}
          </div>

          {res.structure?.warnings?.length > 0 && (
            <Alert tone="warn" title="Structure notes">
              <ul className="list-disc space-y-0.5 pl-4">
                {res.structure.warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            </Alert>
          )}

          {res.entities.map((e) => {
            const isC = e.return_form === "1120";
            const lines: Lines = [
              { label: "Book net income", value: e.book_income },
              {
                label: "Meals not deductible, Sec. 274(n)",
                value: e.meals_nondeductible,
                indent: true,
              },
              {
                label: "Entertainment not deductible, Sec. 274(a)",
                value: e.entertainment_nondeductible,
                indent: true,
              },
            ];
            if (e.return_form === "1065")
              lines.push({
                label: "Guaranteed payments, Sec. 707(c) (deducted)",
                value: e.guaranteed_payments,
                indent: true,
              });
            for (const [k, v] of Object.entries(e.separately_stated ?? {}))
              lines.push({
                label: `Separately stated: ${k.replaceAll("_", " ")}`,
                value: v,
                indent: true,
              });
            lines.push({
              label: isC ? "Taxable income" : "Ordinary business income",
              value: e.ordinary_business_income,
              strong: true,
            });
            if (isC)
              lines.push({
                label: "Corporate income tax after credits, Sec. 11(b)",
                value: e.federal_tax,
                strong: true,
              });
            if (nonZero(e.state_tax))
              lines.push({
                label: `Entity state tax (${e.state_tax_kind})`,
                value: e.state_tax,
              });
            if (nonZero(e.rd_credit))
              lines.push({
                label: "Research credit, Sec. 41",
                value: e.rd_credit,
              });
            for (const k of e.k1s) {
              const who = k.owner_name || "Owner";
              const outside =
                k.owner_kind === "outside"
                  ? ", outside owner, not taxed in this plan"
                  : "";
              lines.push({
                label: isC
                  ? `Dividends to ${who} (${pct(k.profit_pct)}${outside})`
                  : `K-1 to ${who} (${pct(k.profit_pct)}${outside})`,
                value: isC ? k.ordinary_dividends : k.ordinary_income,
                indent: true,
              });
              if (nonZero(k.guaranteed_payments))
                lines.push({
                  label: `Guaranteed payments to ${who}`,
                  value: k.guaranteed_payments,
                  indent: true,
                });
            }
            return (
              <ResultCard
                key={e.entity_id}
                title={e.name}
                subtitle={`Form ${e.return_form}${e.state ? `, ${e.state}` : ""}`}
                lines={lines}
                flags={e.flags}
                onTrace={() =>
                  setTrace({ title: `${e.name} trace`, lines: e.trace })
                }
              />
            );
          })}
          {res.taxpayers.map((t) => {
            const L = (k: string) => String(t[k] ?? "0");
            const opt = (label: string, k: string, sign = 1, indent = false) =>
              nonZero(L(k))
                ? [{ label, value: sign < 0 ? `-${L(k)}` : L(k), indent }]
                : [];
            const itemizing = L("itemizing") === "1";
            const lines: Lines = [
              { label: "Wages", value: L("wages") },
              {
                label: "K-1 ordinary income (after loss limits)",
                value: L("k1_income"),
              },
              ...opt("Guaranteed payments", "guaranteed_payments"),
              ...opt("Interest", "interest"),
              ...opt("Ordinary dividends", "ordinary_dividends"),
              ...opt("Capital gain or (loss)", "capital_gain"),
              ...opt("Passive income or (loss) allowed", "passive_income"),
              ...opt(
                "Deductible part of SE tax, Sec. 164(f)",
                "se_tax_deduction",
                -1,
                true,
              ),
              ...opt(
                "Self-employed health insurance, Sec. 162(l)",
                "se_health",
                -1,
                true,
              ),
              ...opt("HSA deduction, Sec. 223", "hsa", -1, true),
              ...opt(
                "Self-employed retirement, Sec. 404",
                "se_retirement",
                -1,
                true,
              ),
              { label: "Adjusted gross income", value: L("agi"), strong: true },
              {
                label: itemizing
                  ? `Itemized deductions (SALT ${money(L("salt"))})`
                  : "Standard deduction",
                value: `-${L("deduction")}`,
                indent: true,
              },
              {
                label: "QBI deduction, Sec. 199A",
                value: `-${L("qbi_deduction")}`,
                indent: true,
              },
              {
                label: "Taxable income",
                value: L("taxable_income"),
                strong: true,
              },
              { label: "Income tax, Sec. 1", value: L("income_tax") },
              ...opt("Alternative minimum tax, Sec. 55", "amt"),
              ...opt("Child tax credit, Sec. 24", "ctc", -1),
              ...opt("Research credit, Sec. 41", "rd_credit", -1),
              ...opt("Self-employment tax, Schedule SE", "se_tax"),
              ...opt(
                "Additional Medicare tax, Sec. 3101(b)(2)",
                "additional_medicare",
              ),
              ...opt("Net investment income tax, Sec. 1411", "niit"),
              ...opt("Additional child tax credit (refundable)", "actc", -1),
              {
                label: "Total federal tax",
                value: L("total_federal_tax"),
                strong: true,
              },
              ...(t.state_return
                ? [
                    {
                      label: `${t.state_return.state} income tax after PTET credit`,
                      value: t.state_return.total_tax,
                    },
                  ]
                : []),
              { label: "Total tax", value: L("total_tax"), strong: true },
              ...(nonZero(
                sumCents([
                  L("federal_withholding"),
                  L("federal_estimates_paid"),
                ]),
              )
                ? [
                    {
                      label: "Withholding and estimates paid",
                      value: `-${sumCents([L("federal_withholding"), L("federal_estimates_paid")])}`,
                      indent: true,
                    },
                  ]
                : []),
              {
                label: "Federal balance due (refund)",
                value: L("federal_balance_due"),
              },
            ];
            return (
              <ResultCard
                key={t.taxpayer_id}
                title={t.name}
                subtitle={`Form 1040, ${FILING_STATUS[t.filing_status] ?? t.filing_status}${t.state ? `, ${t.state}` : ""}`}
                lines={lines}
                flags={[...t.flags, ...(t.state_return?.flags ?? [])]}
                errors={t.checks}
                onTrace={() =>
                  setTrace({
                    title: `${t.name} trace`,
                    lines: [...t.trace, ...(t.state_return?.trace ?? [])],
                  })
                }
              >
                <div className="grid gap-4 border-t border-slate-100 px-5 py-4 md:grid-cols-2">
                  <div>
                    <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
                      Federal estimates, Sec. 6654
                    </p>
                    {t.estimates.length === 0 ? (
                      <p className="mt-1 text-sm text-slate-600">
                        No estimates required: withholding and credits cover the
                        safe harbor.
                      </p>
                    ) : (
                      <table className="mt-1 w-full text-sm">
                        <tbody>
                          {t.estimates.map((q) => (
                            <tr key={q.quarter}>
                              <td className="py-0.5">
                                Q{q.quarter}, due {dateOnly(q.due_date)}
                              </td>
                              <td className="py-0.5 text-right tabular-nums">
                                {usd(q.required)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                    {nonZero(L("estimate_remaining")) && (
                      <p className="mt-1 text-xs text-slate-500">
                        Still to pay for the year:{" "}
                        {usd(L("estimate_remaining"))}
                      </p>
                    )}
                  </div>
                  <div>
                    <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
                      Planning room
                    </p>
                    <ul className="mt-1 space-y-0.5 text-sm text-slate-700">
                      <li>401(k) deferral room: {usd(L("deferral_room"))}</li>
                      <li>
                        Self-employed retirement room:{" "}
                        {usd(L("se_retirement_room"))}
                      </li>
                      {nonZero(L("qbi_carryforward")) && (
                        <li>
                          QBI loss carryforward: {usd(L("qbi_carryforward"))}
                        </li>
                      )}
                    </ul>
                  </div>
                </div>
              </ResultCard>
            );
          })}
        </>
      )}
      {trace && (
        <Sheet
          open
          onOpenChange={(o) => !o && setTrace(null)}
          title={trace.title}
          subtitle="Every computed line with its rule, authority and inputs"
        >
          <Trace lines={trace.lines} />
        </Sheet>
      )}
    </StepPage>
  );
}

function ResultCard({
  title,
  subtitle,
  lines,
  flags,
  errors = [],
  onTrace,
  children,
}: {
  title: string;
  subtitle: string;
  lines: Lines;
  flags: string[];
  errors?: string[];
  onTrace: () => void;
  children?: React.ReactNode;
}) {
  return (
    <Card
      title={title}
      description={subtitle}
      actions={
        <Button
          variant="secondary"
          size="sm"
          icon={<ListTree className="h-4 w-4" />}
          onClick={onTrace}
        >
          View trace
        </Button>
      }
      padded={false}
    >
      <table className="table-base">
        <tbody>
          {lines.map((l) => (
            <tr key={l.label} className={l.strong ? "bg-slate-50/70" : ""}>
              <td
                className={
                  l.indent
                    ? "pl-8 text-slate-600"
                    : l.strong
                      ? "font-semibold"
                      : ""
                }
              >
                {l.label}
              </td>
              <td className={`num ${l.strong ? "font-semibold" : ""}`}>
                {money(l.value)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {children}
      {(flags.length > 0 || errors.length > 0) && (
        <div className="space-y-2 border-t border-slate-100 px-5 py-3">
          {errors.map((c) => (
            <Alert key={c} tone="bad">
              {c}
            </Alert>
          ))}
          {flags.length > 0 && (
            <ul className="list-disc space-y-0.5 pl-5 text-xs text-slate-500">
              {flags.map((f) => (
                <li key={f}>{f}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </Card>
  );
}

function nonZero(v: string | undefined | null): boolean {
  return v != null && Number(v) !== 0;
}
