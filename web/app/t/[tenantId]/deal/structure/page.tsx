"use client";

import { Download, Plus, Trash2 } from "lucide-react";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import ClientHeader from "@/components/client/ClientHeader";
import { useDeal } from "@/components/deal/useDeal";
import { Alert, Button, Card, Input, Spinner } from "@/components/ui";
import { get, patch } from "@/lib/api";
import { friendly, pct } from "@/lib/format";
import type { Deal, StructEdge } from "@/lib/types";

type Side = "before" | "after";

function Chart({ edges }: { edges: StructEdge[] }) {
  // Group by owned entity; top-level holders are owners that are not themselves owned.
  const owned = useMemo(() => {
    const m = new Map<string, StructEdge[]>();
    for (const e of edges)
      if (e.owned) m.set(e.owned, [...(m.get(e.owned) ?? []), e]);
    return m;
  }, [edges]);
  const ownedNames = new Set(owned.keys());
  const roots = [...new Set(edges.map((e) => e.owner))].filter(
    (o) => o && !ownedNames.has(o),
  );
  const children = (owner: string) =>
    edges.filter((e) => e.owner === owner && e.owned);
  const render = (
    name: string,
    seen: Set<string>,
    depth: number,
  ): React.ReactNode => (
    <ul className={depth ? "ml-5 border-l border-slate-200 pl-4" : ""}>
      {children(name).map((e) => (
        <li key={`${e.owner}-${e.owned}`} className="py-1">
          <span className="rounded-md border border-slate-200 bg-white px-2 py-1 text-sm">
            {e.owned}{" "}
            <span className="text-xs text-slate-500">
              {e.pct ? pct(e.pct) : ""}
            </span>
          </span>
          {!seen.has(e.owned) &&
            render(e.owned, new Set([...seen, e.owned]), depth + 1)}
        </li>
      ))}
    </ul>
  );
  if (edges.length === 0)
    return <p className="text-sm text-slate-500">No ownership entered.</p>;
  return (
    <div className="space-y-3">
      {roots.map((r) => (
        <div key={r}>
          <p className="text-sm font-medium">{r}</p>
          {render(r, new Set([r]), 1)}
        </div>
      ))}
    </div>
  );
}

export default function DealStructure() {
  const { tenantId } = useParams<{ tenantId: string }>();
  const { base, deal, setDeal, ws, error, canEdit } = useDeal(tenantId);
  const [edges, setEdges] = useState<Record<Side, StructEdge[]>>({
    before: [],
    after: [],
  });
  useEffect(() => {
    if (deal)
      setEdges({
        before: deal.structure.before ?? [],
        after: deal.structure.after ?? [],
      });
  }, [deal]);

  async function save() {
    try {
      const clean = (xs: StructEdge[]) =>
        xs.filter((e) => e.owner.trim() && e.owned.trim());
      setDeal(
        await patch<Deal>(`${base}/deal`, {
          structure: { before: clean(edges.before), after: clean(edges.after) },
        }),
      );
      toast.success("Saved.");
    } catch (e) {
      toast.error(friendly(e));
    }
  }
  async function loadCurrent() {
    try {
      const r = await get<{ edges: StructEdge[] }>(
        `${base}/deal/structure/current`,
      );
      setEdges({ ...edges, before: r.edges });
      toast.success(
        `Loaded ${r.edges.length} ownership lines from the client families. Save to keep them.`,
      );
    } catch (e) {
      toast.error(friendly(e));
    }
  }
  const set = (side: Side, i: number, k: keyof StructEdge, v: string) =>
    setEdges({
      ...edges,
      [side]: edges[side].map((e, j) => (j === i ? { ...e, [k]: v } : e)),
    });

  return (
    <>
      <ClientHeader tenantId={tenantId} name={ws?.name} />
      <main className="mx-auto max-w-6xl space-y-6 px-4 py-8 sm:px-6">
        {error && <Alert tone="bad">{error}</Alert>}
        {!deal && !error && <Spinner />}
        {deal && (
          <>
            <div className="flex justify-end gap-2">
              {canEdit && (
                <>
                  <Button
                    variant="secondary"
                    icon={<Download className="h-4 w-4" />}
                    onClick={() => void loadCurrent()}
                  >
                    Start before chart from client families
                  </Button>
                  <Button onClick={() => void save()}>Save charts</Button>
                </>
              )}
            </div>
            <div className="grid gap-6 lg:grid-cols-2">
              {(["before", "after"] as Side[]).map((side) => (
                <Card
                  key={side}
                  title={
                    side === "before" ? "Before the deal" : "After the deal"
                  }
                  description={
                    side === "before"
                      ? "Ownership today."
                      : "Proposed ownership at close, such as a new holding company, rollover or F reorganization."
                  }
                >
                  <Chart
                    edges={edges[side].filter((e) => e.owner && e.owned)}
                  />
                  <table className="mt-4 w-full text-sm">
                    <thead className="text-left text-xs uppercase text-slate-500">
                      <tr>
                        <th className="py-1">Owner</th>
                        <th className="py-1">Owns</th>
                        <th className="w-24 py-1">%</th>
                        <th className="w-8" />
                      </tr>
                    </thead>
                    <tbody>
                      {edges[side].map((e, i) => (
                        <tr key={i}>
                          <td className="py-1 pr-2">
                            <Input
                              aria-label="Owner"
                              disabled={!canEdit}
                              className="h-8"
                              value={e.owner}
                              onChange={(ev) =>
                                set(side, i, "owner", ev.target.value)
                              }
                            />
                          </td>
                          <td className="py-1 pr-2">
                            <Input
                              aria-label="Owns"
                              disabled={!canEdit}
                              className="h-8"
                              value={e.owned}
                              onChange={(ev) =>
                                set(side, i, "owned", ev.target.value)
                              }
                            />
                          </td>
                          <td className="py-1 pr-2">
                            <Input
                              aria-label="Percent"
                              disabled={!canEdit}
                              className="h-8"
                              inputMode="decimal"
                              value={e.pct}
                              onChange={(ev) =>
                                set(side, i, "pct", ev.target.value)
                              }
                            />
                          </td>
                          <td>
                            {canEdit && (
                              <button
                                aria-label="Remove line"
                                className="text-slate-400 hover:text-rose-600"
                                onClick={() =>
                                  setEdges({
                                    ...edges,
                                    [side]: edges[side].filter(
                                      (_, j) => j !== i,
                                    ),
                                  })
                                }
                              >
                                <Trash2 className="h-4 w-4" />
                              </button>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {canEdit && (
                    <div className="mt-2 flex gap-2">
                      <Button
                        size="sm"
                        variant="ghost"
                        icon={<Plus className="h-4 w-4" />}
                        onClick={() =>
                          setEdges({
                            ...edges,
                            [side]: [
                              ...edges[side],
                              { owner: "", owned: "", pct: "" },
                            ],
                          })
                        }
                      >
                        Add line
                      </Button>
                      {side === "after" &&
                        edges.after.length === 0 &&
                        edges.before.length > 0 && (
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() =>
                              setEdges({
                                ...edges,
                                after: edges.before.map((x) => ({ ...x })),
                              })
                            }
                          >
                            Copy the before chart
                          </Button>
                        )}
                    </div>
                  )}
                </Card>
              ))}
            </div>
          </>
        )}
      </main>
    </>
  );
}
