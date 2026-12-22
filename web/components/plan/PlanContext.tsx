"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { get } from "@/lib/api";
import { friendly } from "@/lib/format";
import type { Plan, PlanStatus, StepKey, Workspace } from "@/lib/types";

type Ctx = {
  tenantId: string;
  planId: string;
  base: string;
  planBase: string;
  ws: Workspace;
  plan: Plan;
  status: PlanStatus;
  refresh: () => Promise<void>;
  canEdit: boolean;
  canSetup: boolean;
  canConnect: boolean;
  step: (k: StepKey) => PlanStatus["steps"][number];
};

const PlanCtx = createContext<Ctx | null>(null);

export function usePlan(): Ctx {
  const c = useContext(PlanCtx);
  if (!c) throw new Error("usePlan outside PlanProvider");
  return c;
}

export function PlanProvider({
  tenantId,
  planId,
  children,
  fallback,
}: {
  tenantId: string;
  planId: string;
  children: React.ReactNode;
  fallback: (error: string) => React.ReactNode;
}) {
  const base = `/t/${tenantId}`;
  const planBase = `${base}/plans/${planId}`;
  const [ws, setWs] = useState<Workspace | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [status, setStatus] = useState<PlanStatus | null>(null);
  const [error, setError] = useState("");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [w, p, s] = await Promise.all([
        get<Workspace>(base),
        get<Plan>(planBase),
        get<PlanStatus>(`${planBase}/status`),
      ]);
      setWs(w);
      setPlan(p);
      setStatus(s);
      setError("");
    } catch (e) {
      setError(friendly(e));
    }
  }, [base, planBase]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // Background work (book pulls, PDFs): poll until it finishes.
  useEffect(() => {
    if (timer.current) clearTimeout(timer.current);
    const busy = status?.steps.some(
      (s) =>
        s.state === "in_progress" &&
        (s.key === "books" || s.key === "deliverable"),
    );
    if (busy) timer.current = setTimeout(() => void refresh(), 3000);
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [status, refresh]);

  if (!ws || !plan || !status) return <>{fallback(error)}</>;
  const value: Ctx = {
    tenantId,
    planId,
    base,
    planBase,
    ws,
    plan,
    status,
    refresh,
    canEdit: Boolean(ws.can.edit_plan_data),
    canSetup: Boolean(ws.can.create_workspace),
    canConnect: Boolean(ws.can.manage_connections),
    step: (k) => status.steps.find((s) => s.key === k)!,
  };
  return <PlanCtx.Provider value={value}>{children}</PlanCtx.Provider>;
}
