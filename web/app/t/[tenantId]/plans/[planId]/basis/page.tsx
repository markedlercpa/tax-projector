"use client";

import { SlidersHorizontal } from "lucide-react";
import { useEffect, useState } from "react";
import { usePlan } from "@/components/plan/PlanContext";
import {
  Alert,
  Badge,
  ButtonLink,
  Card,
  EmptyState,
  Spinner,
} from "@/components/ui";
import { ApiError, get } from "@/lib/api";
import { dateTime, friendly, money } from "@/lib/format";
import type { BasisRow, CalcRun, MultiYearOut } from "@/lib/types";

const LINES: [string, keyof BasisRow, "add" | "less" | "total" | "info"][] = [
  ["Beginning stock or capital basis", "beginning_stock", "info"],
  ["Contributions", "contributions", "add"],
  ["Share of liabilities change (partnership)", "liabilities_change", "add"],
  ["Income and gain items", "income_increases", "add"],
  ["Distributions", "distributions", "less"],
  ["Distributions over basis (capital gain)", "distribution_gain", "info"],
  ["Nondeductible expenses", "nondeductible", "less"],
  ["Losses and deductions this year", "losses_current", "info"],
  ["Suspended losses from prior years", "prior_suspended", "info"],
  ["Loss allowed against stock basis", "loss_allowed_stock", "less"],
  ["Loss allowed against debt basis", "loss_allowed_debt", "less"],
  ["Loss suspended (carries forward)", "loss_suspended", "info"],
  ["Ending stock or capital basis", "ending_stock", "total"],
  ["Beginning debt basis", "beginning_debt", "info"],
  ["Loans made", "loans_made", "add"],
  ["Loan repayments", "loan_repayments", "less"],
  ["Ending debt basis", "ending_debt", "total"],
];

export default function BasisPage() {
  const { planBase, tenantId, planId } = usePlan();
  const [run, setRun] = useState<CalcRun | null>(null);
  const [my, setMy] = useState<MultiYearOut | null>(null);
  const [none, setNone] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    get<CalcRun>(`${planBase}/calculation`)
      .then(setRun)
      .catch((e) =>
        e instanceof ApiError && e.status === 404
          ? setNone(true)
          : setError(friendly(e)),
      );
    get<MultiYearOut>(`${planBase}/multiyear`)
      .then(setMy)
      .catch(() => setMy(null));
  }, [planBase]);

  const rows: BasisRow[] = run?.results.basis ?? [];
  const myRes = my?.result;

  return (
    <>
      <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">
            Basis tracking
          </h1>
          <p className="mt-0.5 text-sm text-slate-500">
            Each owner&apos;s stock, capital and debt basis, rolled forward in
            the order of Treas. Reg. 1.1367-1(f) and Sec. 705. Losses over basis
            are suspended and carried forward.
          </p>
        </div>
        <ButtonLink
          variant="secondary"
          href={`/t/${tenantId}/plans/${planId}/inputs`}
          icon={<SlidersHorizontal className="h-4 w-4" />}
        >
          Edit basis inputs
        </ButtonLink>
      </div>
      {error && <Alert tone="bad">{error}</Alert>}
      {!run && !none && !error && <Spinner />}
      {none && (
        <EmptyState
          title="No calculation yet"
          description="Run the calculation on the results step. Basis shows for each owner with a beginning basis entered on the planning inputs."
        />
      )}
      {run && rows.length === 0 && (
        <EmptyState
          title="No basis entered"
          description="On planning inputs, enter a beginning basis for an owner of an S corporation, partnership or C corporation. Contributions, distributions, loans and liability changes are there too."
        />
      )}
      {run && rows.length > 0 && (
        <div className="space-y-5">
          <p className="text-xs text-slate-500">
            From the calculation run {dateTime(run.created_at)}.
          </p>
          {rows.map((b) => (
            <Card
              key={`${b.taxpayer_id}-${b.entity_id}`}
              title={`${b.taxpayer_name} in ${b.entity_name}`}
              description={b.return_form}
              actions={
                Number(b.loss_suspended) > 0 ? (
                  <Badge tone="warn">{money(b.loss_suspended)} suspended</Badge>
                ) : Number(b.distribution_gain) > 0 ? (
                  <Badge tone="warn">
                    {money(b.distribution_gain)} gain on distributions
                  </Badge>
                ) : (
                  <Badge tone="good">Within basis</Badge>
                )
              }
              padded={false}
            >
              <table className="w-full text-sm">
                <tbody className="divide-y divide-slate-100">
                  {LINES.filter(
                    ([, k, kind]) => kind === "total" || Number(b[k]) !== 0,
                  ).map(([label, k, kind]) => (
                    <tr
                      key={k}
                      className={
                        kind === "total" ? "bg-slate-50 font-medium" : ""
                      }
                    >
                      <td className="px-4 py-2">
                        {kind === "add"
                          ? "Add: "
                          : kind === "less"
                            ? "Less: "
                            : ""}
                        {label}
                      </td>
                      <td className="px-4 py-2 text-right tabular-nums">
                        {money(b[k] as string)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {b.flags.length > 0 && (
                <ul className="list-disc space-y-1 border-t border-slate-100 py-3 pl-9 pr-4 text-xs text-amber-700">
                  {b.flags.map((f) => (
                    <li key={f}>{f}</li>
                  ))}
                </ul>
              )}
            </Card>
          ))}
        </div>
      )}
      {myRes && myRes.years.some((y) => y.basis.length > 0) && (
        <Card
          className="mt-5"
          title="Ending basis by year (multi-year projection)"
          description={`Projection run ${dateTime(myRes.computed_at)}. Rerun it after changing inputs.`}
          padded={false}
        >
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-4 py-2">Owner and entity</th>
                  {myRes.years.map((y) => (
                    <th key={y.tax_year} className="px-4 py-2 text-right">
                      {y.tax_year}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {Array.from(
                  new Map(
                    myRes.years.flatMap((y) =>
                      y.basis.map(
                        (b) => [`${b.taxpayer_id}|${b.entity_id}`, b] as const,
                      ),
                    ),
                  ).values(),
                ).map((b) => (
                  <tr key={`${b.taxpayer_id}|${b.entity_id}`}>
                    <td className="px-4 py-2">
                      {myRes.names[b.taxpayer_id] ?? "Owner"} in {b.entity_name}
                    </td>
                    {myRes.years.map((y) => {
                      const r = y.basis.find(
                        (x) =>
                          x.taxpayer_id === b.taxpayer_id &&
                          x.entity_id === b.entity_id,
                      );
                      return (
                        <td
                          key={y.tax_year}
                          className="px-4 py-2 text-right tabular-nums"
                        >
                          {r ? money(r.ending_stock) : "Sold"}
                          {r && Number(r.ending_debt) > 0 && (
                            <span className="block text-xs text-slate-500">
                              debt {money(r.ending_debt)}
                            </span>
                          )}
                          {r && Number(r.loss_suspended) > 0 && (
                            <span className="block text-xs text-amber-700">
                              susp. {money(r.loss_suspended)}
                            </span>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </>
  );
}
