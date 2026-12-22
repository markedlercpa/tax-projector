"use client";

import type {
  CellKeyDownEvent,
  ColDef,
  RowClassParams,
  ValueFormatterParams,
} from "ag-grid-community";
import { AgGridReact } from "ag-grid-react";
import Link from "next/link";
import {
  AlertTriangle,
  Pencil,
  PencilLine,
  Plus,
  Save,
  Trash2,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { gridTheme, registerGrid } from "@/components/grid";
import { usePlan } from "@/components/plan/PlanContext";
import StepPage from "@/components/plan/StepPage";
import Trace from "@/components/Trace";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  Field,
  GatedButton,
  Input,
  Select,
  Sheet,
  Spinner,
  Tabs,
} from "@/components/ui";
import { del, get, patch, post, put } from "@/lib/api";
import { dateOnly, friendly, money, sumCents, usd } from "@/lib/format";
import type { Adjustment, Grid, GridRow, Taxpayer } from "@/lib/types";

registerGrid();

const METHODS: { value: string; label: string; help: string }[] = [
  {
    value: "annualize",
    label: "Annualize",
    help: "CY YTD ÷ months elapsed × 12.",
  },
  {
    value: "py_seasonality",
    label: "PY seasonality",
    help: "Remaining months follow last year's pattern.",
  },
  {
    value: "fixed",
    label: "Fixed",
    help: "A typed amount per remaining month.",
  },
  {
    value: "hold_at_py",
    label: "Hold at PY",
    help: "Use the prior year amount. Creates an assumption.",
  },
];
const SECTIONS: { key: string; label: string }[] = [
  { key: "income", label: "Income" },
  { key: "cogs", label: "Cost of goods sold" },
  { key: "other_income", label: "Other income" },
  { key: "expense", label: "Expenses" },
  { key: "other_expense", label: "Other expense" },
];
const NUM = [
  "py_actual",
  "py_ytd",
  "cy_ytd",
  "remaining",
  "override",
  "fy_projection",
] as const;

type Row = Partial<GridRow> & {
  kind: "line" | "section" | "subtotal";
  id: string;
  name: string;
};

const fmt = (p: ValueFormatterParams<Row>) =>
  p.data?.kind === "section" ? "" : money(p.value as string);

export default function ProjectionsPage() {
  const { status, canEdit } = usePlan();
  const [tab, setTab] = useState<string>(status.entities[0]?.id ?? "owners");
  return (
    <StepPage step="projections">
      <Tabs
        value={tab}
        onChange={setTab}
        items={[
          ...status.entities.map((e) => ({ value: e.id, label: e.name })),
          { value: "owners", label: "Owner wages" },
        ]}
      />
      {tab === "owners" ? (
        <OwnerWages canEdit={canEdit} />
      ) : (
        <EntityGrid key={tab} entityId={tab} />
      )}
    </StepPage>
  );
}

function EntityGrid({ entityId }: { entityId: string }) {
  const { planBase, refresh, canEdit } = usePlan();
  const url = `${planBase}/entities/${entityId}/projections`;
  const [grid, setGrid] = useState<Grid | null>(null);
  const [selected, setSelected] = useState("");

  const load = useCallback(async () => {
    setGrid(await get<Grid>(url));
  }, [url]);
  useEffect(() => {
    load().catch((e: unknown) => toast.error(friendly(e)));
  }, [load]);

  const rowData = useMemo<Row[]>(() => {
    if (!grid) return [];
    const out: Row[] = [];
    for (const s of SECTIONS) {
      const lines = grid.rows.filter((r) => r.pl_section === s.key);
      if (lines.length === 0) continue;
      out.push({ kind: "section", id: `s-${s.key}`, name: s.label });
      for (const r of lines)
        out.push({ ...r, kind: "line", id: r.tax_category_code });
      const sub: Row = {
        kind: "subtotal",
        id: `t-${s.key}`,
        name: `Total ${s.label.toLowerCase()}`,
      };
      for (const k of NUM)
        (sub as Record<string, unknown>)[k] = sumCents(lines.map((l) => l[k]));
      out.push(sub);
    }
    return out;
  }, [grid]);

  const pinned = useMemo<Row[]>(
    () =>
      grid
        ? [
            {
              kind: "subtotal",
              id: "net",
              name: "Book net income",
              fy_projection: grid.totals.book_net_income,
            },
          ]
        : [],
    [grid],
  );

  const cols = useMemo<ColDef<Row>[]>(
    () => [
      {
        field: "name",
        headerName: "Tax category",
        minWidth: 200,
        flex: 2,
        cellRenderer: (p: { data?: Row }) => {
          const d = p.data;
          if (!d) return null;
          return (
            <span className="flex items-center gap-1.5">
              <span className={d.kind === "line" ? "" : "font-semibold"}>
                {d.name}
              </span>
              {d.overridden && (
                <PencilLine
                  className="h-3.5 w-3.5 text-amber-600"
                  aria-label="Has override"
                />
              )}
              {d.flags && d.flags.length > 0 && (
                <AlertTriangle
                  className="h-3.5 w-3.5 text-amber-500"
                  aria-label="Has flags"
                />
              )}
            </span>
          );
        },
      },
      {
        field: "py_actual",
        headerName: "PY actual",
        type: "rightAligned",
        valueFormatter: fmt,
        minWidth: 112,
      },
      {
        field: "py_ytd",
        headerName: "PY YTD",
        type: "rightAligned",
        valueFormatter: fmt,
        minWidth: 112,
      },
      {
        field: "cy_ytd",
        headerName: "CY YTD",
        type: "rightAligned",
        valueFormatter: fmt,
        minWidth: 112,
      },
      { field: "method_label", headerName: "Method", minWidth: 130 },
      {
        field: "remaining",
        headerName: "Remaining",
        type: "rightAligned",
        valueFormatter: fmt,
        minWidth: 112,
      },
      {
        field: "override",
        headerName: "Overrides",
        type: "rightAligned",
        minWidth: 110,
        valueFormatter: (p) =>
          p.data?.overridden ||
          (p.data?.kind !== "line" && Number(p.value ?? 0) !== 0)
            ? fmt(p)
            : "",
        cellClass: (p) => (p.data?.overridden ? "cell-overridden" : ""),
      },
      {
        field: "fy_projection",
        headerName: "FY projection",
        type: "rightAligned",
        valueFormatter: fmt,
        minWidth: 130,
        cellStyle: { fontWeight: 600 },
      },
    ],
    [],
  );

  const sel = grid?.rows.find((r) => r.tax_category_code === selected);
  const open = (r?: Row) => r?.kind === "line" && setSelected(r.id);

  if (!grid) return <Spinner />;
  if (!grid.batch_id)
    return (
      <EmptyState
        title="No committed books"
        description="Pull, map and commit books before projecting."
      />
    );

  const fromCompany = grid.source_plan ?? null;
  return (
    <>
      {fromCompany && (
        <Alert tone="info" title="From the company's business tax plan">
          This company&apos;s books and projections come from its own plan
          (books through {dateOnly(fromCompany.ytd_period_end)}). This plan
          takes each owner&apos;s K-1 share. To change a projection,{" "}
          <Link
            className="font-medium text-brand-700 underline"
            href={`/t/${fromCompany.tenant_id}/plans/${fromCompany.plan_id}/projections`}
          >
            open the company plan
          </Link>
          .
        </Alert>
      )}
      <div className="mb-4 grid gap-3 sm:grid-cols-3">
        <Summary label="Projected income" value={usd(grid.totals.income)} />
        <Summary
          label="Projected COGS and expenses"
          value={usd(grid.totals.deductions)}
        />
        <Summary
          label="Book net income"
          value={usd(grid.totals.book_net_income)}
          strong
        />
      </div>
      <Card padded={false}>
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-2.5 text-xs text-slate-500">
          <span>
            {grid.months_covered} months actual, {12 - grid.months_covered}{" "}
            projected. Click a line, or press Enter, to change its method, add
            an override or see its trace.
          </span>
          <span className="flex items-center gap-3">
            <span className="flex items-center gap-1">
              <PencilLine className="h-3.5 w-3.5 text-amber-600" aria-hidden />{" "}
              Override
            </span>
            <span className="flex items-center gap-1">
              <AlertTriangle
                className="h-3.5 w-3.5 text-amber-500"
                aria-hidden
              />{" "}
              Flag
            </span>
          </span>
        </div>
        <div>
          <AgGridReact<Row>
            domLayout="autoHeight"
            theme={gridTheme}
            rowData={rowData}
            pinnedBottomRowData={pinned}
            columnDefs={cols}
            defaultColDef={{
              sortable: false,
              suppressMovable: true,
              resizable: true,
              flex: 1,
              minWidth: 112,
            }}
            getRowId={(p) => p.data.id}
            onRowClicked={(e) => open(e.data)}
            onCellKeyDown={(e: CellKeyDownEvent<Row>) => {
              if ((e.event as KeyboardEvent | undefined)?.key === "Enter")
                open(e.data);
            }}
            getRowClass={(p: RowClassParams<Row>) =>
              p.data?.kind === "section"
                ? "row-section"
                : p.data?.kind === "subtotal"
                  ? "row-subtotal"
                  : "cursor-pointer"
            }
            isFullWidthRow={(p) => p.rowNode.data?.kind === "section"}
            fullWidthCellRenderer={(p: { data?: Row }) => (
              <div className="flex h-full items-center px-4 text-xs font-semibold uppercase tracking-wide text-slate-500">
                {p.data?.name}
              </div>
            )}
          />
        </div>
      </Card>
      {sel && (
        <LinePanel
          row={sel}
          entityId={entityId}
          canEdit={canEdit && !fromCompany}
          onClose={() => setSelected("")}
          onChanged={async (g) => {
            if (g) setGrid(g);
            else await load();
            void refresh();
          }}
        />
      )}
    </>
  );
}

function Summary({
  label,
  value,
  strong,
}: {
  label: string;
  value: string;
  strong?: boolean;
}) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-4 py-3 shadow-card">
      <p className="text-xs text-slate-500">{label}</p>
      <p
        className={
          strong
            ? "text-xl font-semibold tabular-nums text-brand-700"
            : "text-xl font-semibold tabular-nums"
        }
      >
        {value}
      </p>
    </div>
  );
}

function LinePanel({
  row,
  entityId,
  canEdit,
  onClose,
  onChanged,
}: {
  row: GridRow;
  entityId: string;
  canEdit: boolean;
  onClose: () => void;
  onChanged: (g?: Grid) => Promise<void>;
}) {
  const { planBase } = usePlan();
  const [method, setMethod] = useState(row.method);
  const [fixed, setFixed] = useState(row.fixed_monthly ?? "");
  const blankOvr = {
    amount: "",
    reason: "",
    category: "Assumption",
    source_note: "",
  };
  const [ovr, setOvr] = useState(blankOvr);
  const [editingOvr, setEditingOvr] = useState<string | null>(null);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => {
    setMethod(row.method);
    setFixed(row.fixed_monthly ?? "");
  }, [row.method, row.fixed_monthly]);

  const dirty =
    method !== row.method ||
    (method === "fixed" && fixed !== (row.fixed_monthly ?? ""));

  async function saveMethod() {
    setErr("");
    if (method === "fixed" && !fixed) {
      setErr("Enter the monthly amount for Fixed.");
      return;
    }
    setBusy("method");
    try {
      const g = await put<Grid>(
        `${planBase}/entities/${entityId}/projections/${row.tax_category_code}`,
        {
          method,
          fixed_monthly: method === "fixed" ? fixed : null,
        },
      );
      toast.success(`${row.name}: method saved.`);
      await onChanged(g);
    } catch (e) {
      setErr(friendly(e));
    } finally {
      setBusy("");
    }
  }

  async function addOverride(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setBusy("ovr");
    try {
      if (editingOvr) {
        await patch(`${planBase}/adjustments/${editingOvr}`, ovr);
      } else {
        await post(`${planBase}/adjustments`, {
          target_kind: "projection",
          entity_id: entityId,
          tax_category_code: row.tax_category_code,
          ...ovr,
        });
      }
      setOvr(blankOvr);
      toast.success(editingOvr ? "Override updated." : "Override added.");
      setEditingOvr(null);
      await onChanged();
    } catch (ex) {
      setErr(friendly(ex));
    } finally {
      setBusy("");
    }
  }

  async function remove(a: Adjustment) {
    setBusy(a.id);
    try {
      await del(`${planBase}/adjustments/${a.id}`);
      toast.success("Override removed.");
      await onChanged();
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy("");
    }
  }

  const readOnly = canEdit ? undefined : "Your role cannot edit projections.";
  return (
    <Sheet
      open
      onOpenChange={(o) => !o && onClose()}
      title={row.name}
      subtitle={`FY projection ${usd(row.fy_projection)}`}
    >
      <dl className="grid grid-cols-4 gap-3 text-center">
        {(
          [
            ["CY YTD", row.cy_ytd],
            ["Remaining", row.remaining],
            ["Overrides", row.override],
            ["FY projection", row.fy_projection],
          ] as const
        ).map(([k, v]) => (
          <div key={k} className="rounded-lg bg-slate-50 px-2 py-2">
            <dt className="text-[11px] text-slate-500">{k}</dt>
            <dd className="text-sm font-semibold tabular-nums">{money(v)}</dd>
          </div>
        ))}
      </dl>

      {row.flags.length > 0 && (
        <Alert tone="warn">
          <ul className="space-y-0.5">
            {row.flags.map((f) => (
              <li key={f}>{f}</li>
            ))}
          </ul>
        </Alert>
      )}
      {err && <Alert tone="bad">{err}</Alert>}

      <section>
        <h3 className="mb-2 text-sm font-semibold">Projection method</h3>
        <div
          className="space-y-2"
          role="radiogroup"
          aria-label="Projection method"
        >
          {METHODS.map((m) => (
            <label
              key={m.value}
              className="flex cursor-pointer items-start gap-3 rounded-lg border border-slate-200 px-3 py-2 has-[:checked]:border-brand-400 has-[:checked]:bg-brand-50/50"
            >
              <input
                type="radio"
                name="method"
                className="mt-1 accent-brand-600"
                value={m.value}
                checked={method === m.value}
                disabled={!canEdit}
                onChange={() => setMethod(m.value)}
              />
              <span>
                <span className="block text-sm font-medium">{m.label}</span>
                <span className="block text-xs text-slate-500">{m.help}</span>
              </span>
            </label>
          ))}
        </div>
        {method === "fixed" && (
          <div className="mt-3 max-w-xs">
            <Field label="Amount per remaining month" htmlFor="fixed">
              <Input
                id="fixed"
                inputMode="decimal"
                value={fixed}
                onChange={(e) => setFixed(e.target.value)}
                placeholder="6000.00"
              />
            </Field>
          </div>
        )}
        <div className="mt-3">
          <GatedButton
            reason={readOnly ?? (!dirty ? "No changes to save." : undefined)}
            loading={busy === "method"}
            onClick={() => void saveMethod()}
          >
            Save method
          </GatedButton>
        </div>
      </section>

      <section>
        <h3 className="mb-2 text-sm font-semibold">Overrides</h3>
        <p className="mb-2 text-xs text-slate-500">
          Added to the full-year projection. Every override needs a reason.
        </p>
        {row.adjustments.length > 0 ? (
          <ul className="mb-3 space-y-2">
            {row.adjustments.map((a) => (
              <li
                key={a.id}
                className="flex items-start justify-between gap-3 rounded-lg border border-amber-200 bg-amber-50/50 px-3 py-2"
              >
                <div className="min-w-0 text-sm">
                  <p className="font-semibold tabular-nums">{usd(a.amount)}</p>
                  <p className="text-slate-700">{a.reason}</p>
                  <p className="text-xs text-slate-500">
                    <Badge tone="warn">{a.category}</Badge> {a.source_note}
                  </p>
                </div>
                {canEdit && (
                  <div className="flex shrink-0 gap-1">
                    <Button
                      variant="ghost"
                      size="sm"
                      aria-label="Edit override"
                      onClick={() => {
                        setEditingOvr(a.id);
                        setOvr({
                          amount: a.amount,
                          reason: a.reason,
                          category: a.category,
                          source_note: a.source_note,
                        });
                      }}
                    >
                      <Pencil className="h-4 w-4" />
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      aria-label="Remove override"
                      loading={busy === a.id}
                      onClick={() => void remove(a)}
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="mb-3 text-sm text-slate-500">None.</p>
        )}
        {canEdit && (
          <form
            onSubmit={addOverride}
            className="space-y-3 rounded-lg border border-slate-200 p-3"
          >
            <div className="grid grid-cols-2 gap-3">
              <Field
                label="Amount"
                htmlFor="oa"
                hint="Use a minus sign to reduce."
              >
                <Input
                  id="oa"
                  required
                  inputMode="decimal"
                  value={ovr.amount}
                  onChange={(e) => setOvr({ ...ovr, amount: e.target.value })}
                  placeholder="2500.00"
                />
              </Field>
              <Field label="Category" htmlFor="oc">
                <Select
                  id="oc"
                  value={ovr.category}
                  onChange={(e) => setOvr({ ...ovr, category: e.target.value })}
                >
                  <option>Assumption</option>
                  <option>Estimate</option>
                  <option>Known event</option>
                </Select>
              </Field>
            </div>
            <Field label="Reason" htmlFor="or">
              <Input
                id="or"
                required
                value={ovr.reason}
                onChange={(e) => setOvr({ ...ovr, reason: e.target.value })}
                placeholder="December bonus accrual"
              />
            </Field>
            <Field
              label="Source"
              htmlFor="os"
              hint="Document name, or who said it and when."
            >
              <Input
                id="os"
                value={ovr.source_note}
                onChange={(e) =>
                  setOvr({ ...ovr, source_note: e.target.value })
                }
                placeholder="Client stated 12/15"
              />
            </Field>
            {editingOvr && (
              <p className="text-xs font-medium text-brand-700">
                Editing an existing override.
              </p>
            )}
            <div className="flex gap-2">
              <Button
                type="submit"
                variant="secondary"
                loading={busy === "ovr"}
                icon={
                  editingOvr ? (
                    <Save className="h-4 w-4" />
                  ) : (
                    <Plus className="h-4 w-4" />
                  )
                }
              >
                {editingOvr ? "Save override" : "Add override"}
              </Button>
              {editingOvr && (
                <Button
                  type="button"
                  variant="ghost"
                  onClick={() => {
                    setEditingOvr(null);
                    setOvr(blankOvr);
                  }}
                >
                  Cancel
                </Button>
              )}
            </div>
          </form>
        )}
      </section>

      <section>
        <h3 className="mb-2 text-sm font-semibold">Calculation trace</h3>
        <Trace lines={row.trace} />
      </section>
    </Sheet>
  );
}

function OwnerWages({ canEdit }: { canEdit: boolean }) {
  const { base, planBase, refresh } = usePlan();
  const [taxpayers, setTaxpayers] = useState<Taxpayer[]>([]);
  const [adjs, setAdjs] = useState<Adjustment[]>([]);
  const [f, setF] = useState({ taxpayer_id: "", amount: "", reason: "" });
  const [editingWage, setEditingWage] = useState<string | null>(null);
  const [busy, setBusy] = useState("");

  const load = useCallback(async () => {
    const [t, a] = await Promise.all([
      get<Taxpayer[]>(`${base}/taxpayers`),
      get<Adjustment[]>(`${planBase}/adjustments`),
    ]);
    setTaxpayers(t);
    setAdjs(a.filter((x) => x.target_kind === "w2_wages"));
  }, [base, planBase]);
  useEffect(() => {
    load().catch((e: unknown) => toast.error(friendly(e)));
  }, [load]);

  async function act(key: string, fn: () => Promise<unknown>, ok: string) {
    setBusy(key);
    try {
      await fn();
      toast.success(ok);
      await Promise.all([load(), refresh()]);
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy("");
    }
  }

  return (
    <div className="space-y-5">
      <Card
        title="Projected W-2 wages"
        description="Full-year W-2 wages each owner receives from an S or C corporation. Flows to the 1040. Partners get guaranteed payments, not wages."
        padded={false}
      >
        <table className="table-base">
          <thead>
            <tr>
              <th>Owner</th>
              <th className="num">Wages</th>
              <th>Reason or source</th>
              <th className="w-0">
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {adjs.map((a) => (
              <tr key={a.id}>
                <td className="font-medium">
                  {taxpayers.find((t) => t.id === a.taxpayer_id)?.display_name}
                </td>
                <td className="num">{usd(a.amount)}</td>
                <td className="text-slate-600">{a.reason}</td>
                <td>
                  {canEdit && (
                    <div className="flex justify-end gap-1">
                      <Button
                        variant="ghost"
                        size="sm"
                        aria-label="Edit wages"
                        onClick={() => {
                          setEditingWage(a.id);
                          setF({
                            taxpayer_id: a.taxpayer_id ?? "",
                            amount: a.amount,
                            reason: a.reason,
                          });
                        }}
                      >
                        <Pencil className="h-4 w-4" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        aria-label="Remove wages"
                        loading={busy === a.id}
                        onClick={() =>
                          void act(
                            a.id,
                            () => del(`${planBase}/adjustments/${a.id}`),
                            "Wages removed.",
                          )
                        }
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
            {adjs.length === 0 && (
              <tr>
                <td
                  colSpan={4}
                  className="py-6 text-center text-sm text-slate-500"
                >
                  No wages entered. Owners with no wages are taxed on K-1 income
                  only.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </Card>
      {canEdit && taxpayers.length > 0 && (
        <Card title={editingWage ? "Edit wages" : "Add wages"}>
          <form
            className="grid items-end gap-3 md:grid-cols-[1fr_160px_2fr_auto]"
            onSubmit={(e) => {
              e.preventDefault();
              void act(
                "add",
                async () => {
                  if (editingWage) {
                    await patch(`${planBase}/adjustments/${editingWage}`, {
                      amount: f.amount,
                      reason: f.reason,
                    });
                  } else {
                    await post(`${planBase}/adjustments`, {
                      target_kind: "w2_wages",
                      ...f,
                      taxpayer_id: f.taxpayer_id || taxpayers[0]?.id,
                    });
                  }
                  setF({ taxpayer_id: "", amount: "", reason: "" });
                  setEditingWage(null);
                },
                editingWage ? "Wages updated." : "Wages added.",
              );
            }}
          >
            <Field label="Owner" htmlFor="wt">
              <Select
                id="wt"
                disabled={editingWage !== null}
                value={f.taxpayer_id || taxpayers[0]?.id}
                onChange={(e) => setF({ ...f, taxpayer_id: e.target.value })}
              >
                {taxpayers.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.display_name}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Full-year wages" htmlFor="wa">
              <Input
                id="wa"
                required
                inputMode="decimal"
                value={f.amount}
                onChange={(e) => setF({ ...f, amount: e.target.value })}
                placeholder="150000.00"
              />
            </Field>
            <Field label="Reason or source" htmlFor="wr">
              <Input
                id="wr"
                required
                value={f.reason}
                onChange={(e) => setF({ ...f, reason: e.target.value })}
                placeholder="Payroll register through 11/30, annualized"
              />
            </Field>
            <div className="flex gap-2">
              <Button type="submit" loading={busy === "add"}>
                {editingWage ? "Save" : "Add"}
              </Button>
              {editingWage && (
                <Button
                  type="button"
                  variant="ghost"
                  onClick={() => {
                    setEditingWage(null);
                    setF({ taxpayer_id: "", amount: "", reason: "" });
                  }}
                >
                  Cancel
                </Button>
              )}
            </div>
          </form>
        </Card>
      )}
    </div>
  );
}
