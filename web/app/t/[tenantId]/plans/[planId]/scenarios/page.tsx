"use client";

import { ArrowLeft, Play } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { usePlan } from "@/components/plan/PlanContext";
import {
  Alert,
  Badge,
  Button,
  ButtonLink,
  Card,
  Field,
  Input,
  Select,
  Spinner,
  Tabs,
} from "@/components/ui";
import { get, post } from "@/lib/api";
import { friendly, money, pct, usd } from "@/lib/format";
import type { Entity } from "@/lib/types";

type CompRow = {
  officer_comp: string;
  income_tax: string;
  payroll_tax_change: string;
  total: string;
  is_current: boolean;
  vs_current: string;
};
type CompOut = {
  entity_name: string;
  rows: CompRow[];
  notes: string[];
  rates_verified: boolean;
};
type ChoiceRow = {
  return_form: string;
  is_current?: boolean;
  individual_tax?: string;
  entity_tax?: string;
  payroll_tax_change?: string;
  total?: string;
  flags?: string[];
  notes?: string[];
  error?: string;
};
type Qsbs = {
  gross_assets: string | null;
  gross_assets_limit: string;
  gross_assets_ok: boolean | null;
  exclusion_cap: string;
  tiers: { years: string; pct: string }[];
  owners: {
    owner: string;
    years_held: string | null;
    exclusion_pct: string | null;
  }[];
  checks: string[];
  authority: string;
};
type ChoiceOut = {
  entity_name: string;
  rows: ChoiceRow[];
  qsbs: Qsbs | null;
  notes: string[];
};

const FORM_NAME: Record<string, string> = {
  "1120-S": "S corporation (1120-S)",
  "1120": "C corporation (1120)",
  "1065": "Partnership (1065)",
  "Schedule C": "Sole proprietor (Schedule C)",
};

const clean = (v: string) => v.replace(/[$,\s]/g, "");

export default function ScenariosPage() {
  const { base, planBase, tenantId, planId } = usePlan();
  const [entities, setEntities] = useState<Entity[] | null>(null);
  const [tab, setTab] = useState<"comp" | "choice">("comp");
  const [error, setError] = useState("");
  useEffect(() => {
    get<Entity[]>(`${base}/entities`)
      .then(setEntities)
      .catch((e) => setError(friendly(e)));
  }, [base]);
  const sCorps = useMemo(
    () => (entities ?? []).filter((e) => e.return_form === "1120-S"),
    [entities],
  );
  const choosable = useMemo(
    () =>
      (entities ?? []).filter((e) =>
        ["1120-S", "1120", "1065", "Schedule C"].includes(e.return_form),
      ),
    [entities],
  );

  return (
    <>
      <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Scenarios</h1>
          <p className="mt-0.5 text-sm text-slate-500">
            What-if runs on the current plan. Nothing here changes the plan or
            the books.
          </p>
        </div>
        <ButtonLink
          variant="secondary"
          href={`/t/${tenantId}/plans/${planId}/results`}
          icon={<ArrowLeft className="h-4 w-4" />}
        >
          Back to results
        </ButtonLink>
      </div>
      {error && <Alert tone="bad">{error}</Alert>}
      {!entities && !error && <Spinner />}
      {entities && (
        <>
          <Tabs
            value={tab}
            onChange={setTab}
            items={[
              { value: "comp", label: "S corp reasonable compensation" },
              { value: "choice", label: "Entity choice and QSBS" },
            ]}
          />
          {tab === "comp" ? (
            <CompPanel planBase={planBase} entities={sCorps} />
          ) : (
            <ChoicePanel planBase={planBase} entities={choosable} />
          )}
        </>
      )}
    </>
  );
}

function CompPanel({
  planBase,
  entities,
}: {
  planBase: string;
  entities: Entity[];
}) {
  const [entityId, setEntityId] = useState(entities[0]?.id ?? "");
  const [amounts, setAmounts] = useState("60000, 90000, 120000, 150000");
  const [out, setOut] = useState<CompOut | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  if (entities.length === 0)
    return <Alert tone="info">No S corporations in this plan.</Alert>;
  const best = out
    ? out.rows.reduce((a, b) => (Number(b.total) < Number(a.total) ? b : a))
    : null;

  async function run() {
    setBusy(true);
    setErr("");
    try {
      const list = amounts
        .split(/[;\n]|,(?=\s)/)
        .map((a) => clean(a))
        .filter(Boolean);
      setOut(
        await post<CompOut>(`${planBase}/scenarios/compensation`, {
          entity_id: entityId,
          amounts: list,
        }),
      );
    } catch (e) {
      setErr(friendly(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      <Card
        title="Officer compensation levels"
        description="Each level moves officer pay between W-2 wages and K-1 income and recomputes the whole plan: entity, 1040s, QBI and state."
      >
        <form
          className="grid gap-4 sm:grid-cols-[1fr_2fr_auto] sm:items-end"
          onSubmit={(e) => {
            e.preventDefault();
            void run();
          }}
        >
          <Field label="S corporation" htmlFor="ce">
            <Select
              id="ce"
              value={entityId}
              onChange={(e) => setEntityId(e.target.value)}
            >
              {entities.map((e) => (
                <option key={e.id} value={e.id}>
                  {e.legal_name}
                </option>
              ))}
            </Select>
          </Field>
          <Field
            label="Annual officer pay to test (separate with a comma and space)"
            htmlFor="ca"
          >
            <Input
              id="ca"
              value={amounts}
              onChange={(e) => setAmounts(e.target.value)}
            />
          </Field>
          <Button
            type="submit"
            loading={busy}
            icon={<Play className="h-4 w-4" />}
          >
            Run
          </Button>
        </form>
        {err && (
          <div className="mt-3">
            <Alert tone="bad">{err}</Alert>
          </div>
        )}
      </Card>
      {out && (
        <Card title={out.entity_name} padded={false}>
          <table className="table-base">
            <thead>
              <tr>
                <th>Officer pay</th>
                <th className="num">Income tax, all returns</th>
                <th className="num">Payroll tax change</th>
                <th className="num">Total</th>
                <th className="num">Vs. current</th>
              </tr>
            </thead>
            <tbody>
              {out.rows.map((r) => (
                <tr
                  key={r.officer_comp}
                  className={r.is_current ? "bg-brand-50/50" : ""}
                >
                  <td>
                    {usd(r.officer_comp)}{" "}
                    {r.is_current && <Badge tone="brand">Current</Badge>}{" "}
                    {best === r && !r.is_current && (
                      <Badge tone="good">Lowest tax</Badge>
                    )}
                  </td>
                  <td className="num">{money(r.income_tax)}</td>
                  <td className="num">{money(r.payroll_tax_change)}</td>
                  <td className="num font-semibold">{money(r.total)}</td>
                  <td className="num">{money(r.vs_current)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <ul className="list-disc space-y-0.5 border-t border-slate-100 py-3 pl-9 pr-5 text-xs text-slate-500">
            {out.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}

function ChoicePanel({
  planBase,
  entities,
}: {
  planBase: string;
  entities: Entity[];
}) {
  const [entityId, setEntityId] = useState(entities[0]?.id ?? "");
  const [officer, setOfficer] = useState("");
  const [dividends, setDividends] = useState("");
  const [out, setOut] = useState<ChoiceOut | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  if (entities.length === 0)
    return <Alert tone="info">No operating entities in this plan.</Alert>;

  async function run() {
    setBusy(true);
    setErr("");
    try {
      setOut(
        await post<ChoiceOut>(`${planBase}/scenarios/entity-choice`, {
          entity_id: entityId,
          officer_comp: officer.trim() ? clean(officer) : null,
          dividends: dividends.trim() ? clean(dividends) : null,
        }),
      );
    } catch (e) {
      setErr(friendly(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      <Card
        title="Compare return types"
        description="Runs the same books as a pass-through, an S corporation and a C corporation. This year's tax only; it does not value later sale or liquidation tax."
      >
        <form
          className="grid gap-4 sm:grid-cols-[1fr_1fr_1fr_auto] sm:items-end"
          onSubmit={(e) => {
            e.preventDefault();
            void run();
          }}
        >
          <Field label="Entity" htmlFor="xe">
            <Select
              id="xe"
              value={entityId}
              onChange={(e) => setEntityId(e.target.value)}
            >
              {entities.map((e) => (
                <option key={e.id} value={e.id}>
                  {e.legal_name}
                </option>
              ))}
            </Select>
          </Field>
          <Field
            label="Officer pay as a corporation"
            htmlFor="xo"
            hint="Blank keeps the books' amount"
          >
            <Input
              id="xo"
              inputMode="decimal"
              value={officer}
              onChange={(e) => setOfficer(e.target.value)}
            />
          </Field>
          <Field label="C corp dividends paid" htmlFor="xd" hint="Blank: none">
            <Input
              id="xd"
              inputMode="decimal"
              value={dividends}
              onChange={(e) => setDividends(e.target.value)}
            />
          </Field>
          <Button
            type="submit"
            loading={busy}
            icon={<Play className="h-4 w-4" />}
          >
            Compare
          </Button>
        </form>
        {err && (
          <div className="mt-3">
            <Alert tone="bad">{err}</Alert>
          </div>
        )}
      </Card>
      {out && (
        <Card title={out.entity_name} padded={false}>
          <table className="table-base">
            <thead>
              <tr>
                <th>Return type</th>
                <th className="num">Owners&apos; tax</th>
                <th className="num">Entity tax</th>
                <th className="num">Payroll tax change</th>
                <th className="num">Total</th>
              </tr>
            </thead>
            <tbody>
              {out.rows.map((r) => (
                <tr
                  key={r.return_form}
                  className={r.is_current ? "bg-brand-50/50" : ""}
                >
                  <td>
                    {FORM_NAME[r.return_form] ?? r.return_form}{" "}
                    {r.is_current && <Badge tone="brand">Current</Badge>}
                    {r.error && (
                      <p className="text-xs text-rose-600">{r.error}</p>
                    )}
                    {[...(r.notes ?? []), ...(r.flags ?? [])].length > 0 && (
                      <ul className="mt-1 list-disc pl-4 text-xs text-slate-500">
                        {[...(r.notes ?? []), ...(r.flags ?? [])].map((n) => (
                          <li key={n}>{n}</li>
                        ))}
                      </ul>
                    )}
                  </td>
                  <td className="num align-top">{money(r.individual_tax)}</td>
                  <td className="num align-top">{money(r.entity_tax)}</td>
                  <td className="num align-top">
                    {money(r.payroll_tax_change)}
                  </td>
                  <td className="num align-top font-semibold">
                    {money(r.total)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <ul className="list-disc space-y-0.5 border-t border-slate-100 py-3 pl-9 pr-5 text-xs text-slate-500">
            {out.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </Card>
      )}
      {out?.qsbs && (
        <Card
          title="Qualified small business stock, Sec. 1202"
          description={out.qsbs.authority}
        >
          <div className="grid gap-5 md:grid-cols-2">
            <div className="space-y-1 text-sm">
              <p>
                Gross assets:{" "}
                {out.qsbs.gross_assets ? (
                  <>
                    {usd(out.qsbs.gross_assets)} of{" "}
                    {usd(out.qsbs.gross_assets_limit)} limit{" "}
                    <Badge tone={out.qsbs.gross_assets_ok ? "good" : "bad"}>
                      {out.qsbs.gross_assets_ok ? "Within limit" : "Over limit"}
                    </Badge>
                  </>
                ) : (
                  <span className="text-slate-500">
                    not entered (Planning inputs, entity)
                  </span>
                )}
              </p>
              <p>
                Exclusion cap per shareholder: {usd(out.qsbs.exclusion_cap)}
              </p>
              <p>
                Exclusion by holding period:{" "}
                {out.qsbs.tiers
                  .filter((t) => Number(t.pct) > 0)
                  .map(
                    (t) =>
                      `${Number(t.years)} years ${pct(Number(t.pct) * 100)}`,
                  )
                  .join(", ")}
              </p>
              {out.qsbs.owners.map((o) => (
                <p key={o.owner}>
                  {o.owner}:{" "}
                  {o.years_held != null
                    ? `${o.years_held} years held, ${pct(Number(o.exclusion_pct) * 100)} exclusion`
                    : "years held not entered (Planning inputs, owner)"}
                </p>
              ))}
            </div>
            <div>
              <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
                Confirm before relying on QSBS
              </p>
              <ul className="list-disc space-y-0.5 pl-4 text-xs text-slate-600">
                {out.qsbs.checks.map((c) => (
                  <li key={c}>{c}</li>
                ))}
              </ul>
            </div>
          </div>
        </Card>
      )}
    </div>
  );
}
