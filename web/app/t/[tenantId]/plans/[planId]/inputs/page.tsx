"use client";

import { ArrowLeft, Save } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { usePlan } from "@/components/plan/PlanContext";
import {
  Alert,
  Button,
  ButtonLink,
  Card,
  Input,
  Spinner,
  Tabs,
} from "@/components/ui";
import { get, put } from "@/lib/api";
import { friendly } from "@/lib/format";
import type { InputDef, InputValue, PlanInputs, Structure } from "@/lib/types";

type Scope = "taxpayer" | "entity" | "owner";
type Target = {
  key: string;
  title: string;
  subtitle: string;
  taxpayer_id: string | null;
  entity_id: string | null;
  form?: string;
};

const keyOf = (
  scope: Scope,
  tp: string | null,
  ent: string | null,
  k: string,
) => `${scope}|${tp ?? ""}|${ent ?? ""}|${k}`;

export default function InputsPage() {
  const { base, planBase, tenantId, planId, canEdit } = usePlan();
  const [data, setData] = useState<PlanInputs | null>(null);
  const [s, setS] = useState<Structure | null>(null);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<Scope>("taxpayer");

  const load = useCallback(async () => {
    try {
      const [d, st] = await Promise.all([
        get<PlanInputs>(`${planBase}/inputs`),
        get<Structure>(`${base}/structure`),
      ]);
      setData(d);
      setS(st);
    } catch (e) {
      setError(friendly(e));
    }
  }, [base, planBase]);
  useEffect(() => {
    void load();
  }, [load]);

  const saved = useMemo(() => {
    const m = new Map<string, InputValue>();
    for (const v of data?.values ?? [])
      m.set(keyOf(v.scope, v.taxpayer_id, v.entity_id, v.key), v);
    return m;
  }, [data]);

  const targets: Record<Scope, Target[]> = useMemo(() => {
    if (!s) return { taxpayer: [], entity: [], owner: [] };
    const name = new Map<string, string>([
      ...s.entities.map((e) => [e.id, e.legal_name] as const),
      ...s.taxpayers.map((t) => [t.id, t.display_name] as const),
    ]);
    return {
      taxpayer: s.taxpayers.map((t) => ({
        key: t.id,
        title: t.display_name,
        subtitle: "Form 1040",
        taxpayer_id: t.id,
        entity_id: null,
      })),
      entity: s.entities
        .filter((e) => e.return_form !== "Disregarded")
        .map((e) => ({
          key: e.id,
          title: e.legal_name,
          subtitle: `Form ${e.return_form}`,
          taxpayer_id: null,
          entity_id: e.id,
          form: e.return_form,
        })),
      owner: s.ownership
        .filter((o) => o.owner_kind === "taxpayer")
        .map((o) => ({
          key: o.id,
          title: `${name.get(o.owner_id)} in ${name.get(o.owned_entity_id)}`,
          subtitle: `${Number(o.profit_pct)}% share`,
          taxpayer_id: o.owner_id,
          entity_id: o.owned_entity_id,
        })),
    };
  }, [s]);

  if (error) return <Alert tone="bad">{error}</Alert>;
  if (!data || !s) return <Spinner />;

  return (
    <>
      <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">
            Planning inputs
          </h1>
          <p className="mt-0.5 text-sm text-slate-500">
            Items the books do not hold: investment income, retirement,
            deductions, prior-year tax and payments, depreciation elections,
            basis and credits. Leave a box blank to use zero.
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
      <Tabs
        value={tab}
        onChange={setTab}
        items={[
          { value: "taxpayer", label: "People" },
          { value: "entity", label: "Entities" },
          { value: "owner", label: "Owner basis and QSBS" },
        ]}
      />
      <div className="space-y-5">
        {targets[tab].length === 0 && (
          <p className="text-sm text-slate-500">
            {tab === "owner"
              ? "Add a person as an owner of an entity first."
              : "Nothing to enter here yet."}
          </p>
        )}
        {targets[tab].map((t) => (
          <InputCard
            key={`${tab}-${t.key}`}
            scope={tab}
            target={t}
            defs={data.catalog[tab].filter(
              (d) =>
                !t.form || d.forms.length === 0 || d.forms.includes(t.form),
            )}
            saved={saved}
            canEdit={canEdit}
            onSave={async (values) => {
              await put(`${planBase}/inputs`, { values });
              toast.success(
                "Inputs saved. Run the calculation again to see the effect.",
              );
              await load();
            }}
          />
        ))}
      </div>
    </>
  );
}

function InputCard({
  scope,
  target,
  defs,
  saved,
  canEdit,
  onSave,
}: {
  scope: Scope;
  target: Target;
  defs: InputDef[];
  saved: Map<string, InputValue>;
  canEdit: boolean;
  onSave: (values: unknown[]) => Promise<void>;
}) {
  const initial = useMemo(() => {
    const m: Record<string, string> = {};
    for (const d of defs) {
      const v = saved.get(
        keyOf(scope, target.taxpayer_id, target.entity_id, d.key),
      );
      m[d.key] = v ? String(Number(v.amount)) : "";
    }
    return m;
  }, [defs, saved, scope, target]);
  const [vals, setVals] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => setVals(initial), [initial]);
  const dirty = defs.filter(
    (d) => (vals[d.key] ?? "") !== (initial[d.key] ?? ""),
  );
  const groups = [...new Set(defs.map((d) => d.group))];

  async function save() {
    setBusy(true);
    setErr("");
    try {
      await onSave(
        dirty.map((d) => ({
          scope,
          taxpayer_id: target.taxpayer_id,
          entity_id: target.entity_id,
          key: d.key,
          amount:
            (vals[d.key] ?? "").trim() === ""
              ? null
              : (vals[d.key] ?? "").replace(/[$,\s]/g, ""),
        })),
      );
    } catch (e) {
      setErr(friendly(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card
      title={target.title}
      description={target.subtitle}
      actions={
        canEdit && (
          <Button
            size="sm"
            disabled={dirty.length === 0}
            loading={busy}
            icon={<Save className="h-4 w-4" />}
            onClick={() => void save()}
          >
            {dirty.length
              ? `Save ${dirty.length} change${dirty.length > 1 ? "s" : ""}`
              : "Saved"}
          </Button>
        )
      }
    >
      <div className="space-y-5">
        {groups.map((g) => (
          <div key={g}>
            <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
              {g}
            </p>
            <div className="grid gap-x-6 gap-y-3 sm:grid-cols-2 xl:grid-cols-3">
              {defs
                .filter((d) => d.group === g)
                .map((d) => {
                  const id = `${scope}-${target.key}-${d.key}`;
                  if (d.kind === "flag")
                    return (
                      <label
                        key={d.key}
                        className="flex items-start gap-2 pt-1 text-sm text-slate-700"
                        title={d.help}
                      >
                        <input
                          type="checkbox"
                          className="mt-0.5"
                          disabled={!canEdit}
                          checked={vals[d.key] === "1"}
                          onChange={(e) =>
                            setVals({
                              ...vals,
                              [d.key]: e.target.checked ? "1" : "",
                            })
                          }
                        />
                        <span>{d.label}</span>
                      </label>
                    );
                  return (
                    <div key={d.key} className="space-y-1">
                      <label
                        htmlFor={id}
                        className="block text-sm font-medium text-slate-700"
                      >
                        {d.label}
                        {d.kind === "percent" ? " (%)" : ""}
                      </label>
                      <Input
                        id={id}
                        inputMode="decimal"
                        disabled={!canEdit}
                        className="text-right tabular-nums"
                        placeholder={d.kind === "money" ? "0" : ""}
                        value={vals[d.key] ?? ""}
                        onChange={(e) =>
                          setVals({ ...vals, [d.key]: e.target.value })
                        }
                      />
                      {d.help && (
                        <p className="text-xs text-slate-500">{d.help}</p>
                      )}
                    </div>
                  );
                })}
            </div>
          </div>
        ))}
        {err && <Alert tone="bad">{err}</Alert>}
      </div>
    </Card>
  );
}
