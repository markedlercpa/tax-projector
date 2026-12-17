"use client";

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import ConnectionTable from "@/components/ConnectionTable";
import { get, post } from "@/lib/api";
import { MONTHS } from "@/lib/format";
import type { Connection, Entity, Workspace } from "@/lib/types";

const RESULTS: Record<string, string> = {
  connected: "QuickBooks connected.",
  cancelled: "QuickBooks connection was cancelled.",
  invalid_state: "The connection link was invalid or already used. Try again.",
  realm_in_use: "That QuickBooks company is already connected to another entity. Ask an Admin.",
  token_exchange_failed: "Intuit did not accept the authorization. Try again.",
  different_realm_connected: "A different QuickBooks company is connected. Disconnect it first.",
};

function EntityInner() {
  const { tenantId, entityId } = useParams<{ tenantId: string; entityId: string }>();
  const qbo = useSearchParams().get("qbo");
  const base = `/t/${tenantId}`;
  const [ws, setWs] = useState<Workspace | null>(null);
  const [entity, setEntity] = useState<Entity | null>(null);
  const [conns, setConns] = useState<Connection[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    Promise.all([
      get<Workspace>(base),
      get<Entity>(`${base}/entities/${entityId}`),
      get<Connection[]>(`${base}/qbo/connections`),
    ])
      .then(([w, e, c]) => {
        setWs(w);
        setEntity(e);
        setConns(c.filter((x) => x.entity_id === entityId));
      })
      .catch((e: Error) => setError(e.message));
  }, [base, entityId]);
  useEffect(load, [load]);

  async function run(fn: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await fn();
      load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function connect() {
    setBusy(true);
    try {
      const r = await post<{ authorize_url: string }>(`${base}/entities/${entityId}/qbo/connect`);
      window.location.assign(r.authorize_url);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  if (!entity || !ws) return <p className="error">{error || "Loading"}</p>;
  const canManage = ws.can.manage_connections;
  const active = entity.qbo_status === "connected" || entity.qbo_status === "needs_reauth";
  return (
    <>
      <div className="crumbs">
        <Link href="/">Client workspaces</Link> / <Link href={base}>{ws.name}</Link>
      </div>
      <h1>{entity.legal_name}</h1>
      <p className="muted">
        Form {entity.return_form}, FYE {MONTHS[entity.fye_month - 1]}, books in {entity.books_source.toUpperCase()}
      </p>
      {qbo && (
        <p className={qbo === "connected" ? "ok" : "error"}>{RESULTS[qbo] ?? `QuickBooks: ${qbo}`}</p>
      )}
      {error && <p className="error">{error}</p>}
      <h2>QuickBooks</h2>
      <ConnectionTable rows={conns} />
      <div className="row" style={{ marginTop: 10 }}>
        {canManage ? (
          <>
            {entity.qbo_status !== "connected" && (
              <button disabled={busy} onClick={connect}>
                {entity.qbo_status === "needs_reauth" ? "Reconnect QuickBooks" : "Connect QuickBooks"}
              </button>
            )}
            {active && (
              <button
                className="secondary"
                disabled={busy}
                onClick={() => run(() => post(`${base}/entities/${entityId}/qbo/refresh`))}
              >
                Refresh token now
              </button>
            )}
            {active && (
              <button
                className="danger"
                disabled={busy}
                onClick={() => {
                  if (confirm("Disconnect QuickBooks? The token is revoked at Intuit and deleted.")) {
                    void run(() => post(`${base}/entities/${entityId}/qbo/disconnect`));
                  }
                }}
              >
                Disconnect
              </button>
            )}
          </>
        ) : (
          <span className="muted">Only an Admin can connect or disconnect QuickBooks.</span>
        )}
      </div>
    </>
  );
}

export default function EntityPage() {
  return (
    <Suspense>
      <EntityInner />
    </Suspense>
  );
}
