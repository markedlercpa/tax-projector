"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { get, post } from "@/lib/api";
import ConnectionTable from "@/components/ConnectionTable";
import { MONTHS } from "@/lib/format";
import type { Connection, Entity, Plan, Taxpayer, Workspace } from "@/lib/types";

export default function WorkspacePage() {
  const { tenantId } = useParams<{ tenantId: string }>();
  const base = `/t/${tenantId}`;
  const [ws, setWs] = useState<Workspace | null>(null);
  const [entities, setEntities] = useState<Entity[]>([]);
  const [taxpayers, setTaxpayers] = useState<Taxpayer[]>([]);
  const [plans, setPlans] = useState<Plan[]>([]);
  const [conns, setConns] = useState<Connection[]>([]);
  const [error, setError] = useState("");
  const [ent, setEnt] = useState({ legal_name: "", fye_month: "12" });
  const [tp, setTp] = useState({ display_name: "", filing_status: "mfj" });
  const [own, setOwn] = useState({ owner_taxpayer_id: "", owned_entity_id: "", profit_pct: "100" });
  const [plan, setPlan] = useState({ tax_year: "2026", ytd_period_end: "2026-11-30" });

  const load = useCallback(() => {
    Promise.all([
      get<Workspace>(base),
      get<Entity[]>(`${base}/entities`),
      get<Taxpayer[]>(`${base}/taxpayers`),
      get<Plan[]>(`${base}/plans`),
      get<Connection[]>(`${base}/qbo/connections`),
    ])
      .then(([w, e, t, p, c]) => {
        setWs(w);
        setEntities(e);
        setTaxpayers(t);
        setPlans(p);
        setConns(c);
      })
      .catch((e: Error) => setError(e.message));
  }, [base]);
  useEffect(load, [load]);

  const act = (fn: () => Promise<unknown>) => async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    try {
      await fn();
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  };

  if (!ws) return <p className="error">{error || "Loading"}</p>;
  const canCreate = ws.can.create_workspace;
  return (
    <>
      <div className="crumbs">
        <Link href="/">Client workspaces</Link>
      </div>
      <h1>{ws.name}</h1>
      <div className="row muted">
        <span>Ignition: {ws.ignition_link || "not linked"}</span>
        <Link href={`${base}/team`}>Team</Link>
      </div>
      {error && <p className="error">{error}</p>}

      <h2>Plans</h2>
      <table className="list">
        <thead>
          <tr>
            <th>Tax year</th>
            <th>YTD period end</th>
            <th>Basis</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          {plans.map((p) => (
            <tr key={p.id}>
              <td>
                <Link href={`${base}/plans/${p.id}`}>{p.tax_year} plan</Link>
              </td>
              <td>{p.ytd_period_end}</td>
              <td>{p.basis}</td>
              <td>{p.status}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {canCreate && (
        <form
          className="inline card"
          onSubmit={act(() => post(`${base}/plans`, { ...plan, tax_year: Number(plan.tax_year) }))}
        >
          <label>
            Tax year
            <input value={plan.tax_year} onChange={(e) => setPlan({ ...plan, tax_year: e.target.value })} />
          </label>
          <label>
            YTD period end (month end)
            <input
              type="date"
              value={plan.ytd_period_end}
              onChange={(e) => setPlan({ ...plan, ytd_period_end: e.target.value })}
            />
          </label>
          <button type="submit">Create plan</button>
        </form>
      )}

      <h2>Entities</h2>
      <table className="list">
        <thead>
          <tr>
            <th>Legal name</th>
            <th>Return</th>
            <th>FYE</th>
            <th>Books</th>
            <th>QuickBooks</th>
          </tr>
        </thead>
        <tbody>
          {entities.map((e) => (
            <tr key={e.id}>
              <td>
                <Link href={`${base}/entities/${e.id}`}>{e.legal_name}</Link>
              </td>
              <td>{e.return_form}</td>
              <td>{MONTHS[e.fye_month - 1]}</td>
              <td>{e.books_source.toUpperCase()}</td>
              <td>{e.qbo_status.replace("_", " ")}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {canCreate && (
        <form
          className="inline card"
          onSubmit={act(() =>
            post(`${base}/entities`, {
              legal_name: ent.legal_name,
              fye_month: Number(ent.fye_month),
              return_form: "1120-S",
              books_source: "qbo",
            }),
          )}
        >
          <label>
            Legal name
            <input value={ent.legal_name} onChange={(e) => setEnt({ ...ent, legal_name: e.target.value })} required />
          </label>
          <label>
            Return form
            <select disabled value="1120-S">
              <option>1120-S</option>
            </select>
          </label>
          <label>
            FYE month
            <select value={ent.fye_month} onChange={(e) => setEnt({ ...ent, fye_month: e.target.value })}>
              {MONTHS.map((m, i) => (
                <option key={m} value={i + 1}>
                  {m}
                </option>
              ))}
            </select>
          </label>
          <label>
            Books source
            <select disabled value="qbo">
              <option value="qbo">QBO</option>
            </select>
          </label>
          <button type="submit">Add entity</button>
        </form>
      )}

      <h2>Taxpayers and ownership</h2>
      <table className="list">
        <thead>
          <tr>
            <th>Taxpayer</th>
            <th>Filing status</th>
          </tr>
        </thead>
        <tbody>
          {taxpayers.map((t) => (
            <tr key={t.id}>
              <td>{t.display_name}</td>
              <td>{t.filing_status.toUpperCase()}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {canCreate && (
        <div className="row">
          <form className="inline card" onSubmit={act(() => post(`${base}/taxpayers`, { ...tp, type: "couple" }))}>
            <label>
              Taxpayer name
              <input value={tp.display_name} onChange={(e) => setTp({ ...tp, display_name: e.target.value })} required />
            </label>
            <label>
              Filing status
              <select value={tp.filing_status} onChange={(e) => setTp({ ...tp, filing_status: e.target.value })}>
                <option value="mfj">MFJ</option>
                <option value="single">Single</option>
              </select>
            </label>
            <button type="submit">Add taxpayer</button>
          </form>
          <form className="inline card" onSubmit={act(() => post(`${base}/ownership`, own))}>
            <label>
              Owner
              <select value={own.owner_taxpayer_id} onChange={(e) => setOwn({ ...own, owner_taxpayer_id: e.target.value })} required>
                <option value="">Select</option>
                {taxpayers.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.display_name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Entity
              <select value={own.owned_entity_id} onChange={(e) => setOwn({ ...own, owned_entity_id: e.target.value })} required>
                <option value="">Select</option>
                {entities.map((e) => (
                  <option key={e.id} value={e.id}>
                    {e.legal_name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Profit %
              <input value={own.profit_pct} onChange={(e) => setOwn({ ...own, profit_pct: e.target.value })} />
            </label>
            <button type="submit">Add ownership</button>
          </form>
        </div>
      )}

      <h2>QuickBooks connections</h2>
      <ConnectionTable rows={conns} />
    </>
  );
}
