"use client";

import {
  CheckCircle2,
  CloudDownload,
  FileSpreadsheet,
  History,
  Trash2,
  XCircle,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { usePlan } from "@/components/plan/PlanContext";
import StepPage from "@/components/plan/StepPage";
import TbEditor from "@/components/plan/TbEditor";
import { Badge, Button, Card, GatedButton, cx } from "@/components/ui";
import { del, get, post } from "@/lib/api";
import {
  BOOKS_SOURCES,
  QBO_STATUS,
  dateOnly,
  dateTime,
  friendly,
  usd,
} from "@/lib/format";
import type { Batch } from "@/lib/types";

const SOURCE_LABEL: Record<string, string> = {
  qbo: "QuickBooks",
  synthetic_seed: "Synthetic sample",
  import: "File import",
  manual: "Manual entry",
};

const BATCH_STATUS: Record<
  string,
  { label: string; tone: "good" | "warn" | "bad" | "neutral" | "brand" }
> = {
  queued: { label: "Pulling", tone: "brand" },
  pulled: { label: "Loaded, not committed", tone: "warn" },
  committed: { label: "Committed", tone: "good" },
  failed: { label: "Failed", tone: "bad" },
};

export default function BooksPage() {
  const { status, base, planBase, refresh, canEdit } = usePlan();
  const [busy, setBusy] = useState("");
  const [editing, setEditing] = useState("");
  const [history, setHistory] = useState<Record<string, Batch[]>>({});

  async function pull(entityId: string, name: string) {
    setBusy(entityId);
    try {
      await post(`${planBase}/entities/${entityId}/pull`);
      toast.info(`Pulling books for ${name}. This takes a few seconds.`);
      await refresh();
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy("");
    }
  }

  async function discard(batchId: string, name: string) {
    if (
      !confirm(
        `Discard the uncommitted books for ${name}? Committed books are not affected.`,
      )
    )
      return;
    setBusy(batchId);
    try {
      await del(`${base}/batches/${batchId}`);
      toast.success("Books discarded.");
      setHistory({});
      await refresh();
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy("");
    }
  }

  async function toggleHistory(entityId: string) {
    if (history[entityId]) {
      const h = { ...history };
      delete h[entityId];
      setHistory(h);
      return;
    }
    try {
      const all = await get<Batch[]>(`${planBase}/batches`);
      setHistory({
        ...history,
        [entityId]: all.filter((b) => b.entity_id === entityId),
      });
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  return (
    <StepPage step="books">
      {status.entities.map((e) => {
        if (e.company_plan)
          return (
            <Card key={e.id}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="font-medium text-slate-900">{e.name}</p>
                  <p className="text-sm text-slate-600">
                    Books come from the company&apos;s own business tax plan
                    (through {e.company_plan.ytd_period_end}). This plan takes
                    the K-1 share.
                  </p>
                </div>
                <Link
                  className="text-sm font-medium text-brand-700 underline"
                  href={`/t/${e.company_plan.tenant_id}/plans/${e.company_plan.plan_id}/books`}
                >
                  Open the company plan
                </Link>
              </div>
            </Card>
          );
        const lb = e.latest_batch;
        const isQbo = e.books_source === "qbo";
        const srcShort =
          BOOKS_SOURCES.find((b) => b.value === e.books_source)?.short ??
          e.books_source;
        const editReason = !canEdit
          ? "Your role cannot import data."
          : !e.periods
            ? "The plan's YTD date doesn't fit this entity's fiscal year."
            : undefined;
        const q = QBO_STATUS[e.qbo_status] ?? {
          label: e.qbo_status,
          tone: "neutral" as const,
        };
        const pulling = lb?.status === "queued";
        const reason = !canEdit
          ? "Your role cannot import data."
          : e.qbo_status !== "connected"
            ? "Connect QuickBooks in Setup first."
            : pulling
              ? "A pull is already running."
              : undefined;
        const bs = lb
          ? (BATCH_STATUS[lb.status] ?? {
              label: lb.status,
              tone: "neutral" as const,
            })
          : null;
        return (
          <Card
            key={e.id}
            title={e.name}
            description={
              <span className="flex flex-wrap items-center gap-2">
                {isQbo ? (
                  <>
                    QuickBooks <Badge tone={q.tone}>{q.label}</Badge>
                  </>
                ) : (
                  <>Books from {srcShort}</>
                )}
                {lb && <>Last loaded {dateTime(lb.created_at)}</>}
              </span>
            }
            actions={
              <>
                <Button
                  variant="ghost"
                  size="sm"
                  icon={<History className="h-4 w-4" />}
                  onClick={() => void toggleHistory(e.id)}
                >
                  {history[e.id] ? "Hide history" : "History"}
                </Button>
                {isQbo ? (
                  <GatedButton
                    reason={reason}
                    loading={busy === e.id || pulling}
                    icon={<CloudDownload className="h-4 w-4" />}
                    variant={lb ? "secondary" : "primary"}
                    onClick={() => void pull(e.id, e.name)}
                  >
                    {pulling ? "Pulling" : lb ? "Pull again" : "Pull books"}
                  </GatedButton>
                ) : (
                  editing !== e.id && (
                    <GatedButton
                      reason={editReason}
                      icon={<FileSpreadsheet className="h-4 w-4" />}
                      variant={lb ? "secondary" : "primary"}
                      onClick={() => setEditing(e.id)}
                    >
                      {lb
                        ? "Replace trial balance"
                        : e.books_source === "import"
                          ? "Import trial balance"
                          : "Enter trial balance"}
                    </GatedButton>
                  )
                )}
              </>
            }
          >
            {!lb && e.outdated_batches > 0 && (
              <p className="mb-4 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">
                Books on file are for earlier plan dates. Load them again for
                the current dates.
              </p>
            )}
            {editing === e.id && e.periods && (
              <div className="mb-5">
                <TbEditor
                  base={base}
                  planBase={planBase}
                  entityId={e.id}
                  entityName={e.name}
                  periods={e.periods}
                  defaultMode={
                    e.books_source === "manual" ? "manual" : "import"
                  }
                  lastBatchId={lb && lb.status !== "failed" ? lb.id : null}
                  onCancel={() => setEditing("")}
                  onSaved={async () => {
                    setEditing("");
                    await refresh();
                  }}
                />
              </div>
            )}
            {!lb && editing !== e.id && (
              <p className="text-sm text-slate-500">
                {isQbo
                  ? "No books pulled yet. Pull trial balances for the prior year end, prior YTD and current YTD."
                  : "No trial balance yet. Import a file or enter balances for the prior year end, prior YTD and current YTD."}
              </p>
            )}
            {lb && (
              <div className="space-y-4">
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  {bs && <Badge tone={bs.tone}>{bs.label}</Badge>}
                  {lb.source === "synthetic_seed" && (
                    <Badge>Synthetic sample data</Badge>
                  )}
                  {lb.status === "pulled" && (
                    <span className="text-slate-500">
                      Map accounts and commit in the next step.
                    </span>
                  )}
                  {canEdit &&
                    (lb.status === "pulled" || lb.status === "failed") && (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="ml-auto"
                        loading={busy === lb.id}
                        icon={<Trash2 className="h-4 w-4" />}
                        onClick={() => void discard(lb.id, e.name)}
                      >
                        Discard
                      </Button>
                    )}
                </div>
                {lb.error && (
                  <p className="text-sm text-rose-700">{lb.error}</p>
                )}
                {lb.checks.length > 0 && (
                  <div>
                    <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
                      Debits equal credits
                    </p>
                    <div className="grid gap-3 sm:grid-cols-3">
                      {lb.checks.map((c) => (
                        <div
                          key={c.as_of}
                          className={cx(
                            "rounded-lg border px-4 py-3",
                            c.balanced
                              ? "border-emerald-200 bg-emerald-50/50"
                              : "border-rose-200 bg-rose-50/50",
                          )}
                        >
                          <div className="flex items-center justify-between">
                            <p className="text-sm font-medium">{c.label}</p>
                            {c.balanced ? (
                              <CheckCircle2
                                className="h-4 w-4 text-emerald-600"
                                aria-label="Balanced"
                              />
                            ) : (
                              <XCircle
                                className="h-4 w-4 text-rose-600"
                                aria-label="Out of balance"
                              />
                            )}
                          </div>
                          <p className="text-xs text-slate-500">
                            As of {dateOnly(c.as_of)}, {c.lines} lines
                          </p>
                          <p
                            className={cx(
                              "mt-1 text-sm tabular-nums",
                              c.balanced ? "text-emerald-800" : "text-rose-800",
                            )}
                          >
                            {c.balanced
                              ? `${usd(c.debits)} each side`
                              : `Off by ${usd(c.difference)}`}
                          </p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
            {history[e.id] && (
              <div className="mt-5 border-t border-slate-100 pt-4">
                <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
                  History
                </p>
                <table className="table-base">
                  <thead>
                    <tr>
                      <th>Loaded</th>
                      <th>Source</th>
                      <th>Status</th>
                      <th className="num">Lines</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(history[e.id] ?? []).map((b) => (
                      <tr key={b.id}>
                        <td>{dateTime(b.created_at)}</td>
                        <td>{SOURCE_LABEL[b.source] ?? b.source}</td>
                        <td>
                          <Badge
                            tone={BATCH_STATUS[b.status]?.tone ?? "neutral"}
                          >
                            {BATCH_STATUS[b.status]?.label ?? b.status}
                          </Badge>
                        </td>
                        <td className="num">{b.row_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        );
      })}
      <p className="text-xs text-slate-500">
        Each pull, import or entry is saved as a new batch. Committed batches
        never change; the newest committed batch drives projections.
      </p>
    </StepPage>
  );
}
