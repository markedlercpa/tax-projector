"use client";

import type { CellClassParams, CellValueChangedEvent, ColDef, ValueFormatterParams } from "ag-grid-community";
import { AgGridReact } from "ag-grid-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import RatesBanner from "@/components/RatesBanner";
import Trace from "@/components/Trace";
import { registerGrid } from "@/components/grid";
import { del, get, post, put } from "@/lib/api";
import { money } from "@/lib/format";
import type { Grid, GridRow, Workspace } from "@/lib/types";

registerGrid();

const METHODS: Record<string, string> = {
  annualize: "Annualize",
  py_seasonality: "PY seasonality",
  fixed: "Fixed",
  hold_at_py: "Hold at PY",
};
const fmt = (p: ValueFormatterParams<GridRow>) => money(p.value as string);

export default function ProjectionsPage() {
  const { tenantId, planId, entityId } = useParams<{ tenantId: string; planId: string; entityId: string }>();
  const base = `/t/${tenantId}`;
  const gridUrl = `${base}/plans/${planId}/entities/${entityId}/projections`;
  const [ws, setWs] = useState<Workspace | null>(null);
  const [grid, setGrid] = useState<Grid | null>(null);
  const [selected, setSelected] = useState<string>("");
  const [ovr, setOvr] = useState({ amount: "", reason: "", category: "Assumption", source_note: "" });
  const [error, setError] = useState("");

  const load = useCallback(() => {
    Promise.all([get<Workspace>(base), get<Grid>(gridUrl)])
      .then(([w, g]) => {
        setWs(w);
        setGrid(g);
      })
      .catch((e: Error) => setError(e.message));
  }, [base, gridUrl]);
  useEffect(load, [load]);

  const canEdit = Boolean(ws?.can.edit_plan_data);
  const cols = useMemo<ColDef<GridRow>[]>(
    () => [
      { field: "name", headerName: "Tax category", flex: 2, pinned: "left" },
      { field: "py_actual", headerName: "PY actual", type: "rightAligned", valueFormatter: fmt },
      { field: "py_ytd", headerName: "PY YTD", type: "rightAligned", valueFormatter: fmt },
      { field: "cy_ytd", headerName: "CY YTD", type: "rightAligned", valueFormatter: fmt },
      {
        field: "method",
        headerName: "Method",
        editable: canEdit,
        cellEditor: "agSelectCellEditor",
        cellEditorParams: { values: Object.keys(METHODS) },
        valueFormatter: (p) => METHODS[p.value as string] ?? String(p.value),
      },
      {
        field: "fixed_monthly",
        headerName: "Fixed / month",
        type: "rightAligned",
        editable: (p) => canEdit && p.data?.method === "fixed",
        valueFormatter: fmt,
      },
      { field: "remaining", headerName: "Remaining", type: "rightAligned", valueFormatter: fmt },
      {
        field: "override",
        headerName: "Override",
        type: "rightAligned",
        valueFormatter: (p) => (p.data?.overridden ? `${money(p.value as string)} *` : ""),
        cellClass: (p: CellClassParams<GridRow>) => (p.data?.overridden ? "cell-overridden" : ""),
      },
      {
        field: "fy_projection",
        headerName: "FY projection",
        type: "rightAligned",
        valueFormatter: fmt,
        cellStyle: { fontWeight: 700 },
      },
    ],
    [canEdit],
  );

  async function onChange(e: CellValueChangedEvent<GridRow>) {
    setError("");
    const row = e.data;
    try {
      if (e.colDef.field === "method" && row.method === "fixed" && !row.fixed_monthly) {
        setError("Enter the Fixed / month amount, then choose Fixed.");
        load();
        return;
      }
      const g = await put<Grid>(`${gridUrl}/${row.tax_category_code}`, {
        method: row.method,
        fixed_monthly: row.method === "fixed" ? String(row.fixed_monthly ?? "") || null : null,
      });
      setGrid(g);
    } catch (err) {
      setError((err as Error).message);
      load();
    }
  }

  async function addOverride(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      await post(`${base}/plans/${planId}/adjustments`, {
        target_kind: "projection",
        entity_id: entityId,
        tax_category_code: selected,
        ...ovr,
      });
      setOvr({ amount: "", reason: "", category: "Assumption", source_note: "" });
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  const sel = grid?.rows.find((r) => r.tax_category_code === selected);
  return (
    <>
      <div className="crumbs">
        <Link href="/">Client workspaces</Link> / <Link href={base}>{ws?.name}</Link> /{" "}
        <Link href={`${base}/plans/${planId}`}>Plan</Link>
      </div>
      <h1>Projections: {grid?.entity_name}</h1>
      <RatesBanner verified={grid?.rates_verified} />
      {error && <p className="error">{error}</p>}
      {grid && !grid.batch_id && <p className="error">No committed books batch yet. Pull, map and commit books first.</p>}
      {grid && (
        <p className="muted">
          {grid.months_covered} months actual, {12 - grid.months_covered} remaining. Double-click Method to change it.
          Click a row to see its trace or add an override. * marks an overridden line.
        </p>
      )}
      <div className="grid-wrap" style={{ height: 520 }}>
        <AgGridReact<GridRow>
          rowData={grid?.rows ?? []}
          columnDefs={cols}
          getRowId={(p) => p.data.tax_category_code}
          onCellValueChanged={onChange}
          onRowClicked={(e) => setSelected(e.data?.tax_category_code ?? "")}
          rowSelection={{ mode: "singleRow", checkboxes: false, enableClickSelection: true }}
        />
      </div>
      {grid && (
        <div className="card" style={{ marginTop: 10 }}>
          <div className="row">
            <span>Projected income {money(grid.totals.income)}</span>
            <span>Projected COGS and expense {money(grid.totals.deductions)}</span>
            <strong>Book net income {money(grid.totals.book_net_income)}</strong>
          </div>
        </div>
      )}
      {sel && (
        <div className="card">
          <h2 style={{ marginTop: 0 }}>{sel.name}</h2>
          {sel.flags.map((f) => (
            <div className="muted" key={f}>
              {f}
            </div>
          ))}
          <Trace lines={sel.trace} />
          <h3 style={{ marginTop: 14 }}>Overrides</h3>
          <table className="list">
            <tbody>
              {sel.adjustments.map((a) => (
                <tr key={a.id}>
                  <td className="num">{money(a.amount)}</td>
                  <td>{a.category}</td>
                  <td>{a.reason}</td>
                  <td>{a.source_note}</td>
                  <td>
                    {canEdit && (
                      <button
                        className="secondary"
                        onClick={() =>
                          del(`${base}/plans/${planId}/adjustments/${a.id}`)
                            .then(load)
                            .catch((e: Error) => setError(e.message))
                        }
                      >
                        Remove
                      </button>
                    )}
                  </td>
                </tr>
              ))}
              {sel.adjustments.length === 0 && (
                <tr>
                  <td className="muted">None</td>
                </tr>
              )}
            </tbody>
          </table>
          {canEdit && (
            <form className="inline" style={{ marginTop: 10 }} onSubmit={addOverride}>
              <label>
                Amount (added to FY)
                <input value={ovr.amount} onChange={(e) => setOvr({ ...ovr, amount: e.target.value })} placeholder="2500.00" required />
              </label>
              <label>
                Reason (required)
                <input value={ovr.reason} onChange={(e) => setOvr({ ...ovr, reason: e.target.value })} required />
              </label>
              <label>
                Category
                <select value={ovr.category} onChange={(e) => setOvr({ ...ovr, category: e.target.value })}>
                  <option>Assumption</option>
                  <option>Estimate</option>
                  <option>Known event</option>
                </select>
              </label>
              <label>
                Source
                <input value={ovr.source_note} onChange={(e) => setOvr({ ...ovr, source_note: e.target.value })} placeholder="Client stated 12/15" />
              </label>
              <button type="submit">Add override</button>
            </form>
          )}
        </div>
      )}
    </>
  );
}
