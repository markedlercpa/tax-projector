"use client";

import { ListTree, Play, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { usePlan } from "@/components/plan/PlanContext";
import StepPage from "@/components/plan/StepPage";
import Trace from "@/components/Trace";
import {
  Alert,
  Button,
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
  dateTime,
  friendly,
  money,
  pct,
  usd,
} from "@/lib/format";
import type { CalcRun, TraceLine } from "@/lib/types";

type Lines = {
  label: string;
  value: string;
  strong?: boolean;
  indent?: boolean;
}[];

export default function ResultsPage() {
  const { planBase, refresh, canEdit, status, plan } = usePlan();
  const [run, setRun] = useState<CalcRun | null | undefined>(undefined);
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
  }, [planBase]);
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
          description="Runs each entity return, allocates K-1s to owners and computes each owner's 1040. C corporation tax adds to the total."
          action={runButton}
        />
      )}
      {run && res && (
        <>
          {stale && (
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

          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Stat
              label="Projected federal tax"
              value={usd(res.projected_federal_tax)}
              emphasis
              hint={
                nonZero(res.corporate_federal_tax)
                  ? "Owners' 1040s plus corporate tax"
                  : "All owners, Form 1040"
              }
            />
            {res.taxpayers.slice(0, 1).map((t) => (
              <Stat
                key="ti"
                label="Taxable income"
                value={usd(t.taxable_income)}
                hint={t.name}
              />
            ))}
            {res.taxpayers.slice(0, 1).map((t) => (
              <Stat
                key="agi"
                label="Adjusted gross income"
                value={usd(t.agi)}
                hint={t.name}
              />
            ))}
            {res.entities
              .slice(0, 1)
              .map((e) =>
                e.return_form === "1120" ? (
                  <Stat
                    key="ctax"
                    label="Corporate income tax"
                    value={usd(e.income_tax)}
                    hint={e.name}
                  />
                ) : (
                  <Stat
                    key="obi"
                    label="Ordinary business income"
                    value={usd(e.ordinary_business_income)}
                    hint={e.name}
                  />
                ),
              )}
          </div>

          {res.entities.map((e) => {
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
            if (e.return_form === "1120") {
              lines.push(
                {
                  label: "Taxable income",
                  value: e.taxable_income ?? "0",
                  strong: true,
                },
                {
                  label: "Corporate income tax, Sec. 11(b)",
                  value: e.income_tax ?? "0",
                  strong: true,
                },
              );
            } else {
              if (e.return_form === "1065")
                lines.push({
                  label: "Guaranteed payments, Sec. 707(c) (deducted above)",
                  value: e.guaranteed_payments ?? "0",
                  indent: true,
                });
              lines.push({
                label: "Ordinary business income",
                value: e.ordinary_business_income ?? "0",
                strong: true,
              });
              for (const k of e.k1s) {
                lines.push({
                  label: `K-1 to ${k.owner_name} (${pct(k.profit_pct)})`,
                  value: k.ordinary_income,
                  indent: true,
                });
                if (e.return_form === "1065" && nonZero(k.guaranteed_payments))
                  lines.push({
                    label: `Guaranteed payments to ${k.owner_name}`,
                    value: k.guaranteed_payments ?? "0",
                    indent: true,
                  });
              }
            }
            return (
              <ResultCard
                key={e.entity_id}
                title={e.name}
                subtitle={`Form ${e.return_form}`}
                lines={lines}
                flags={e.flags}
                onTrace={() =>
                  setTrace({ title: `${e.name} trace`, lines: e.trace })
                }
              />
            );
          })}
          {res.taxpayers.map((t) => {
            const lines: Lines = [
              { label: "W-2 wages", value: t.w2_wages },
              { label: "K-1 ordinary income", value: t.k1_income },
              ...(nonZero(t.guaranteed_payments)
                ? [
                    {
                      label: "Guaranteed payments",
                      value: t.guaranteed_payments ?? "0",
                    },
                  ]
                : []),
              ...(nonZero(t.se_tax_deduction)
                ? [
                    {
                      label: "Deductible part of SE tax, Sec. 164(f)",
                      value: `-${t.se_tax_deduction}`,
                      indent: true,
                    },
                  ]
                : []),
              { label: "Adjusted gross income", value: t.agi, strong: true },
              {
                label: "Standard deduction",
                value: t.standard_deduction,
                indent: true,
              },
              {
                label: "QBI deduction (simplified)",
                value: t.qbi_deduction,
                indent: true,
              },
              {
                label: "Taxable income",
                value: t.taxable_income,
                strong: true,
              },
              { label: "Income tax", value: t.income_tax },
              ...(nonZero(t.se_tax)
                ? [
                    {
                      label: "Self-employment tax, Schedule SE",
                      value: t.se_tax ?? "0",
                    },
                  ]
                : []),
              {
                label: "Total federal tax",
                value: t.total_federal_tax,
                strong: true,
              },
            ];
            return (
              <ResultCard
                key={t.taxpayer_id}
                title={t.name}
                subtitle={`Form 1040, ${FILING_STATUS[t.filing_status] ?? t.filing_status}`}
                lines={lines}
                flags={t.flags}
                errors={t.checks}
                onTrace={() =>
                  setTrace({ title: `${t.name} trace`, lines: t.trace })
                }
              />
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
}: {
  title: string;
  subtitle: string;
  lines: Lines;
  flags: string[];
  errors?: string[];
  onTrace: () => void;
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
