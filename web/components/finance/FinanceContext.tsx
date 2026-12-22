"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
} from "react";
import { get } from "@/lib/api";
import { friendly } from "@/lib/format";
import type { FinOverview } from "@/lib/finance";
import type { Entity, Workspace } from "@/lib/types";

type Ctx = {
  tenantId: string;
  base: string;
  ws: Workspace | null;
  entities: Entity[];
  entityId: string;
  setEntityId: (id: string) => void;
  overview: FinOverview | null;
  /** `/t/{id}/finance/entities/{entityId}` */
  eBase: string;
  reload: () => Promise<void>;
  error: string;
};

const FinanceCtx = createContext<Ctx | null>(null);

export function FinanceProvider({
  tenantId,
  children,
}: {
  tenantId: string;
  children: React.ReactNode;
}) {
  const base = `/t/${tenantId}`;
  const [ws, setWs] = useState<Workspace | null>(null);
  const [entities, setEntities] = useState<Entity[]>([]);
  const [entityId, setEntityIdState] = useState("");
  const [overview, setOverview] = useState<FinOverview | null>(null);
  const [error, setError] = useState("");
  const key = `fin-entity-${tenantId}`;

  useEffect(() => {
    (async () => {
      try {
        const [w, es] = await Promise.all([
          get<Workspace>(base),
          get<Entity[]>(`${base}/entities`),
        ]);
        setWs(w);
        setEntities(es);
        const saved =
          typeof window !== "undefined"
            ? window.localStorage.getItem(key)
            : null;
        const pick = es.find((e) => e.id === saved) ?? es[0];
        if (pick) setEntityIdState(pick.id);
      } catch (e) {
        setError(friendly(e));
      }
    })();
  }, [base, key]);

  const setEntityId = useCallback(
    (id: string) => {
      setEntityIdState(id);
      setOverview(null);
      if (typeof window !== "undefined") window.localStorage.setItem(key, id);
    },
    [key],
  );

  const eBase = entityId ? `${base}/finance/entities/${entityId}` : "";
  const reload = useCallback(async () => {
    if (!eBase) return;
    try {
      setOverview(await get<FinOverview>(eBase));
      setError("");
    } catch (e) {
      setError(friendly(e));
    }
  }, [eBase]);
  useEffect(() => {
    void reload();
  }, [reload]);

  return (
    <FinanceCtx.Provider
      value={{
        tenantId,
        base,
        ws,
        entities,
        entityId,
        setEntityId,
        overview,
        eBase,
        reload,
        error,
      }}
    >
      {children}
    </FinanceCtx.Provider>
  );
}

export function useFinance(): Ctx {
  const c = useContext(FinanceCtx);
  if (!c) throw new Error("useFinance outside FinanceProvider");
  return c;
}
