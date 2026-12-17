"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import RatesBanner from "@/components/RatesBanner";
import Trace from "@/components/Trace";
import { ApiError, del, download, get, post } from "@/lib/api";
import { dateTime, money } from "@/lib/format";
import type {
  Adjustment,
  Batch,
  CalcRun,
  Deliverable,
  Entity,
  Plan,
  Taxpayer,
  Workspace,
} from "@/lib/types";

export default function PlanPage() {
  const { tenantId, planId } = useParams<{ tenantId: string; planId: string }>();
  const base = `/t/${tenantId}`;
  const planBase = `${base}/plans/${planId}`;
  const [ws, setWs] = useState<Workspace | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [entities, setEntities] = useState<Entity[]>([]);
  const [taxpayers, setTaxpayers] = useState<Taxpayer[]>([]);
  const [batches, setBatches] = useState<Batch[]>([]);
  const [details, setDetails] = useState<Record<string, Batch>>({});
  const [adjs, setAdjs] = useState<Adjustment[]>([]);
  const [run, setRun] = useState<CalcRun | null>(null);
  const [delivs, setDelivs] = useState<Deliverable[]>([]);
  const [rates, setRates] = useState<boolean | undefined>(undefined);
  const [wage, setWage] = useState({ taxpayer_id: "", amount: "", reason: "" });
  const [openTrace, setOpenTrace] = useState<string>("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [w, p, e, t, b, a, d] = await Promise.all([
        get<Workspace>(base),
        get<Plan>(planBase),
        get<Entity[]>(`${base}/entities`),
        get<Taxpayer[]>(`${base}/taxpayers`),
        get<Batch[]>(`${planBase}/batches`),
        get<Adjustment[]>(`${planBase}/adjustments`),
        get<Deliverable[]>(`${planBase}/deliverables`),
      ]);
      setWs(w);
      setPlan(p);
      setEntities(e);
      setTaxpayers(t);
      setBatches(b);
      setAdjs(a);
      setDelivs(d);
      const det: Record<string, Batch> = {};
      await Promise.all(
        b.slice(0, 6).map(async (x) => {
          det[x.id] = await get<Batch>(`${base}/batches/${x.id}`);
        }),
      );
      setDetails(det);
      get<{ verified: boolean }>(`/rates/${p.tax_year}`).then((r) => setRates(r.verified));
      get<CalcRun>(`${planBase}/calculation`)
        .then(setRun)
        .catch((err: unknown) => {
          if (!(err instanceof ApiError && err.status === 404)) throw err;
        });
    } catch (err) {
      setError((err as Error).message);
    }
  }, [base, planBase]);
  useEffect(() => {
    void load();
  }, [load]);

  // Poll while a job is queued.
  useEffect(() => {
    const pending = batches.some((b) => b.status === "queued") || delivs.some((d) => d.status === "queued");
    if (!pending) return;
    const t = setTimeout(() => void load(), 2500);
    return () => clearTimeout(t);
  }, [batches, delivs, load]);

  async function act(fn: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await fn();
      await load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (!ws || !plan) return <p className="error">{error || "Loading"}</p>;
  const canEdit = ws.can.edit_plan_data;
  const wages = adjs.filter((a) => a.target_kind === "w2_wages");
  const res = run?.results;

  return (
    <>
      <div className="crumbs">
        <Link href="/">Client workspaces</Link> / <Link href={base}>{ws.name}</Link>
      </div>
      <h1>
        {ws.name}: {plan.tax_year} plan
      </h1>
      <p className="muted">
        YTD through {plan.ytd_period_end}, {plan.basis} basis
      </p>
      <RatesBanner verified={rates} />
      {error && <p className="error">{error}</p>}

      <h2>Books</h2>
      {entities.map((e) => {
        const eb = batches.filter((b) => b.entity_id === e.id);
        return (
          <div className="card" key={e.id}>
            <div className="row">
              <h3 style={{ margin: 0 }}>{e.legal_name}</h3>
              <span className="tag">QuickBooks: {e.qbo_status.replace("_", " ")}</span>
              {canEdit && e.qbo_status === "connected" && (
                <button disabled={busy} onClick={() => act(() => post(`${planBase}/entities/${e.id}/pull`))}>
                  Pull books
                </button>
              )}
              {e.qbo_status !== "connected" && <Link href={`${base}/entities/${e.id}`}>Connect QuickBooks</Link>}
              <Link href={`${planBase}/entities/${e.id}/mapping`}>Mapping</Link>
              <Link href={`${planBase}/entities/${e.id}/projections`}>Projections</Link>
            </div>
            <table className="list" style={{ marginTop: 8 }}>
              <thead>
                <tr>
                  <th>Pulled</th>
                  <th>Source</th>
                  <th>Status</th>
                  <th>Rows</th>
                  <th>Debits = credits</th>
                  <th>Unmapped</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {eb.map((b) => {
                  const d = details[b.id];
                  return (
                    <tr key={b.id}>
                      <td>{dateTime(b.created_at)}</td>
                      <td>{b.source === "synthetic_seed" ? "Synthetic seed" : "QBO"}</td>
                      <td>
                        {b.status}
                        {b.error && <div className="error">{b.error}</div>}
                      </td>
                      <td>{b.row_count}</td>
                      <td>
                        {d?.checks?.map((c) => (
                          <div key={c.as_of}>
                            <span className={`tag ${c.balanced ? "good" : "bad"}`}>
                              {c.label} {c.as_of}: {c.balanced ? "balanced" : `off by ${money(c.difference)}`}
                            </span>
                          </div>
                        ))}
                      </td>
                      <td>{d?.unmapped_count ?? ""}</td>
                      <td>
                        {canEdit && b.status === "pulled" && (
                          <button disabled={busy} onClick={() => act(() => post(`${base}/batches/${b.id}/commit`))}>
                            Commit batch
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
                {eb.length === 0 && (
                  <tr>
                    <td colSpan={7} className="muted">
                      No books pulled yet.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        );
      })}

      <h2>Owner W-2 wages</h2>
      <table className="list">
        <thead>
          <tr>
            <th>Taxpayer</th>
            <th className="num">Amount</th>
            <th>Reason</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {wages.map((a) => (
            <tr key={a.id}>
              <td>{taxpayers.find((t) => t.id === a.taxpayer_id)?.display_name}</td>
              <td className="num">{money(a.amount)}</td>
              <td>{a.reason}</td>
              <td>
                {canEdit && (
                  <button className="secondary" onClick={() => act(() => del(`${planBase}/adjustments/${a.id}`))}>
                    Remove
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {canEdit && (
        <form
          className="inline card"
          style={{ marginTop: 8 }}
          onSubmit={(e) => {
            e.preventDefault();
            void act(async () => {
              await post(`${planBase}/adjustments`, { target_kind: "w2_wages", ...wage });
              setWage({ taxpayer_id: "", amount: "", reason: "" });
            });
          }}
        >
          <label>
            Taxpayer
            <select value={wage.taxpayer_id} onChange={(e) => setWage({ ...wage, taxpayer_id: e.target.value })} required>
              <option value="">Select</option>
              {taxpayers.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.display_name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Projected W-2 wages
            <input value={wage.amount} onChange={(e) => setWage({ ...wage, amount: e.target.value })} placeholder="150000.00" required />
          </label>
          <label>
            Reason or source
            <input value={wage.reason} onChange={(e) => setWage({ ...wage, reason: e.target.value })} required />
          </label>
          <button type="submit">Add wages</button>
        </form>
      )}

      <h2>Calculation</h2>
      <div className="row">
        {canEdit && (
          <button disabled={busy} onClick={() => act(async () => setRun(await post<CalcRun>(`${planBase}/calculate`)))}>
            Run calculation
          </button>
        )}
        {run && <span className="muted">Last run {dateTime(run.created_at)}, snapshot {run.snapshot_hash.slice(0, 12)}</span>}
      </div>
      {res && (
        <>
          <div className="card" style={{ marginTop: 10 }}>
            <div className="muted">Projected federal tax</div>
            <div style={{ fontSize: 28, fontWeight: 700 }}>${money(res.projected_federal_tax)}</div>
          </div>
          {res.entities.map((e) => (
            <div className="card" key={e.entity_id}>
              <h3>
                {e.name} (Form {e.return_form})
              </h3>
              <table className="list">
                <tbody>
                  <tr>
                    <td>Book net income</td>
                    <td className="num">{money(e.book_income)}</td>
                  </tr>
                  <tr>
                    <td>M-1 meals not deductible, Sec. 274(n)</td>
                    <td className="num">{money(e.meals_nondeductible)}</td>
                  </tr>
                  <tr>
                    <td>M-1 entertainment not deductible, Sec. 274(a)</td>
                    <td className="num">{money(e.entertainment_nondeductible)}</td>
                  </tr>
                  <tr>
                    <td>
                      <strong>Ordinary business income</strong>
                    </td>
                    <td className="num">
                      <strong>{money(e.ordinary_business_income)}</strong>
                    </td>
                  </tr>
                  {e.k1s.map((k) => (
                    <tr key={k.owner_id}>
                      <td>
                        K-1 to {k.owner_name} ({Number(k.profit_pct)}%)
                      </td>
                      <td className="num">{money(k.ordinary_income)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {e.flags.map((f) => (
                <div className="muted" key={f}>
                  {f}
                </div>
              ))}
              <button className="secondary" onClick={() => setOpenTrace(openTrace === e.entity_id ? "" : e.entity_id)}>
                {openTrace === e.entity_id ? "Hide" : "Show"} calculation trace
              </button>
              {openTrace === e.entity_id && <Trace lines={e.trace} />}
            </div>
          ))}
          {res.taxpayers.map((t) => (
            <div className="card" key={t.taxpayer_id}>
              <h3>
                {t.name}, Form 1040 ({t.filing_status.toUpperCase()})
              </h3>
              <table className="list">
                <tbody>
                  {(
                    [
                      ["W-2 wages", t.w2_wages],
                      ["K-1 ordinary income", t.k1_income],
                      ["Adjusted gross income", t.agi],
                      ["Standard deduction", t.standard_deduction],
                      ["QBI deduction (simplified)", t.qbi_deduction],
                      ["Taxable income", t.taxable_income],
                      ["Total federal tax", t.total_federal_tax],
                    ] as const
                  ).map(([label, v]) => (
                    <tr key={label}>
                      <td>{label}</td>
                      <td className="num">{money(v)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {t.flags.map((f) => (
                <div className="muted" key={f}>
                  {f}
                </div>
              ))}
              {t.checks.map((c) => (
                <div className="error" key={c}>
                  {c}
                </div>
              ))}
              <button className="secondary" onClick={() => setOpenTrace(openTrace === t.taxpayer_id ? "" : t.taxpayer_id)}>
                {openTrace === t.taxpayer_id ? "Hide" : "Show"} calculation trace
              </button>
              {openTrace === t.taxpayer_id && <Trace lines={t.trace} />}
            </div>
          ))}
        </>
      )}

      <h2>Draft PDF</h2>
      <div className="row">
        {canEdit && (
          <button disabled={busy || !run} onClick={() => act(() => post(`${planBase}/pdf`))}>
            Generate Draft PDF
          </button>
        )}
        {!run && <span className="muted">Run the calculation first.</span>}
      </div>
      <table className="list" style={{ marginTop: 8 }}>
        <thead>
          <tr>
            <th>Version</th>
            <th>Created</th>
            <th>Status</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {delivs.map((d) => (
            <tr key={d.id}>
              <td>v{d.version} (Draft)</td>
              <td>{dateTime(d.created_at)}</td>
              <td>
                {d.status}
                {d.error && <div className="error">{d.error}</div>}
              </td>
              <td>
                {d.status === "ready" && (
                  <button
                    className="secondary"
                    onClick={() =>
                      download(`${base}/deliverables/${d.id}/download`, `${ws.name} ${plan.tax_year} Tax Plan.pdf`).catch(
                        (e: Error) => setError(e.message),
                      )
                    }
                  >
                    Download
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
