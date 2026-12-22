"use client";

import { useCallback, useEffect, useState } from "react";
import { get } from "@/lib/api";
import { friendly } from "@/lib/format";
import type { Deal, Workspace } from "@/lib/types";

export function useDeal(tenantId: string) {
  const base = `/t/${tenantId}`;
  const [deal, setDeal] = useState<Deal | null>(null);
  const [ws, setWs] = useState<Workspace | null>(null);
  const [error, setError] = useState("");
  const reload = useCallback(async () => {
    try {
      const [w, d] = await Promise.all([
        get<Workspace>(base),
        get<Deal>(`${base}/deal`),
      ]);
      setWs(w);
      setDeal(d);
    } catch (e) {
      setError(friendly(e));
    }
  }, [base]);
  useEffect(() => {
    void reload();
  }, [reload]);
  const canEdit = Boolean(ws?.can.edit_plan_data);
  const canManage = Boolean(ws?.can.create_workspace);
  return {
    base,
    deal,
    setDeal,
    ws,
    error,
    setError,
    reload,
    canEdit,
    canManage,
  };
}
