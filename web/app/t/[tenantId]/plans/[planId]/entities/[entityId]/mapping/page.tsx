"use client";

import type { CellValueChangedEvent, ColDef } from "ag-grid-community";
import { AgGridReact } from "ag-grid-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { registerGrid } from "@/components/grid";
import { get, post, put } from "@/lib/api";
import type { Account, Category, Entity, Workspace } from "@/lib/types";

registerGrid();

export default function MappingPage() {
  const { tenantId, planId, entityId } = useParams<{ tenantId: string; planId: string; entityId: string }>();
  const base = `/t/${tenantId}`;
  const [ws, setWs] = useState<Workspace | null>(null);
  const [entity, setEntity] = useState<Entity | null>(null);
  const [rows, setRows] = useState<Account[]>([]);
  const [cats, setCats] = useState<Category[]>([]);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    Promise.all([
      get<Workspace>(base),
      get<Entity>(`${base}/entities/${entityId}`),
      get<Account[]>(`${base}/entities/${entityId}/accounts`),
      get<Category[]>("/tax-categories"),
    ])
      .then(([w, e, a, c]) => {
        setWs(w);
        setEntity(e);
        setRows(a);
        setCats(c);
      })
      .catch((e: Error) => setError(e.message));
  }, [base, entityId]);
  useEffect(load, [load]);

  const catName = useMemo(() => Object.fromEntries(cats.map((c) => [c.code, `${c.name} (${c.code})`])), [cats]);
  const canEdit = Boolean(ws?.can.edit_plan_data);
  const cols = useMemo<ColDef<Account>[]>(
    () => [
      { field: "name", headerName: "Account", flex: 2, filter: true },
      { field: "acct_type", headerName: "QBO type", flex: 1, filter: true },
      { field: "active", headerName: "Active", width: 90, valueFormatter: (p) => (p.value ? "Yes" : "No") },
      {
        field: "tax_category_code",
        headerName: "Tax category",
        flex: 2,
        editable: canEdit,
        cellEditor: "agSelectCellEditor",
        cellEditorParams: { values: ["", ...cats.map((c) => c.code)] },
        valueFormatter: (p) => (p.value ? (catName[p.value as string] ?? String(p.value)) : "Unmapped"),
        cellStyle: (p) => (p.value ? null : { color: "#b91c1c", fontWeight: 600 }),
      },
      {
        field: "suggested_category_code",
        headerName: "Suggested",
        flex: 2,
        valueFormatter: (p) => (p.value ? (catName[p.value as string] ?? String(p.value)) : ""),
      },
    ],
    [cats, catName, canEdit],
  );

  async function onChange(e: CellValueChangedEvent<Account>) {
    setError("");
    try {
      const code = (e.newValue as string) || null;
      await put(`${base}/entities/${entityId}/accounts/${e.data.id}`, { tax_category_code: code });
      load();
    } catch (err) {
      setError((err as Error).message);
      load();
    }
  }

  const unmapped = rows.filter((r) => !r.tax_category_code).length;
  return (
    <>
      <div className="crumbs">
        <Link href="/">Client workspaces</Link> / <Link href={base}>{ws?.name}</Link> /{" "}
        <Link href={`${base}/plans/${planId}`}>Plan</Link>
      </div>
      <h1>Mapping: {entity?.legal_name}</h1>
      <p className="muted">
        Every account maps to one firm tax category. Unmapped accounts block the batch from committing. Double-click a
        tax category to change it.
      </p>
      {error && <p className="error">{error}</p>}
      <div className="row" style={{ marginBottom: 10 }}>
        <span className={`tag ${unmapped ? "bad" : "good"}`}>{unmapped} unmapped</span>
        {canEdit && unmapped > 0 && (
          <button
            onClick={() =>
              post(`${base}/entities/${entityId}/accounts/accept-suggestions`, { accept_suggestions: true })
                .then(load)
                .catch((e: Error) => setError(e.message))
            }
          >
            Accept all suggestions
          </button>
        )}
        <Link href={`${base}/plans/${planId}/entities/${entityId}/projections`}>Projections</Link>
      </div>
      <div className="grid-wrap">
        <AgGridReact<Account>
          rowData={rows}
          columnDefs={cols}
          getRowId={(p) => p.data.id}
          onCellValueChanged={onChange}
          singleClickEdit={false}
        />
      </div>
    </>
  );
}
