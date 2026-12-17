"use client";

import { Download, FileText, Loader2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { usePlan } from "@/components/plan/PlanContext";
import StepPage from "@/components/plan/StepPage";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  GatedButton,
} from "@/components/ui";
import { download, get, post } from "@/lib/api";
import { dateTime, friendly } from "@/lib/format";
import type { Deliverable } from "@/lib/types";

const STATUS: Record<
  string,
  { label: string; tone: "good" | "bad" | "brand" | "neutral" }
> = {
  queued: { label: "Generating", tone: "brand" },
  ready: { label: "Ready", tone: "good" },
  failed: { label: "Failed", tone: "bad" },
};

export default function DeliverablePage() {
  const { base, planBase, refresh, canEdit, status, ws, plan } = usePlan();
  const [rows, setRows] = useState<Deliverable[]>([]);
  const [busy, setBusy] = useState("");
  const prev = useRef<Record<string, string>>({});

  const load = useCallback(async () => {
    const d = await get<Deliverable[]>(`${planBase}/deliverables`);
    for (const x of d) {
      if (prev.current[x.id] === "queued" && x.status === "ready")
        toast.success(`Draft v${x.version} is ready to download.`);
      if (prev.current[x.id] === "queued" && x.status === "failed")
        toast.error(`Draft v${x.version} failed.`);
    }
    prev.current = Object.fromEntries(d.map((x) => [x.id, x.status]));
    setRows(d);
  }, [planBase]);

  useEffect(() => {
    load().catch((e: unknown) => toast.error(friendly(e)));
  }, [load]);
  // Reload the list whenever plan status changes (it polls while a PDF is generating).
  useEffect(() => {
    void load().catch(() => undefined);
  }, [status, load]);

  async function generate() {
    setBusy("gen");
    try {
      await post(`${planBase}/pdf`);
      toast.info("Generating the Draft PDF.");
      await Promise.all([load(), refresh()]);
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy("");
    }
  }

  async function get_(d: Deliverable) {
    setBusy(d.id);
    try {
      await download(
        `${base}/deliverables/${d.id}/download`,
        `${ws.name} ${plan.tax_year} Tax Plan.pdf`,
      );
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy("");
    }
  }

  const generating = rows.some((r) => r.status === "queued");
  const reason = !canEdit
    ? "Your role cannot generate deliverables."
    : !status.calculation_current
      ? "Run the calculation first so the PDF matches current inputs."
      : generating
        ? "A PDF is already generating."
        : undefined;
  const latest = rows[0];

  return (
    <StepPage
      step="deliverable"
      actions={
        <GatedButton
          reason={reason}
          loading={busy === "gen"}
          icon={<FileText className="h-4 w-4" />}
          onClick={() => void generate()}
        >
          Generate Draft PDF
        </GatedButton>
      }
    >
      <Alert tone="info" title="Draft only">
        Every page carries a DRAFT watermark. Manager and Partner sign-off,
        which removes it, comes in a later release.
      </Alert>

      {latest?.status === "ready" && (
        <Card>
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-brand-50 text-brand-700">
                <FileText className="h-5 w-5" aria-hidden />
              </span>
              <div>
                <p className="font-medium">
                  {ws.name} {plan.tax_year} Tax Plan
                </p>
                <p className="text-xs text-slate-500">
                  Draft v{latest.version}, generated{" "}
                  {dateTime(latest.created_at)}
                </p>
              </div>
            </div>
            <Button
              loading={busy === latest.id}
              icon={<Download className="h-4 w-4" />}
              onClick={() => void get_(latest)}
            >
              Download PDF
            </Button>
          </div>
        </Card>
      )}

      {rows.length === 0 ? (
        <EmptyState
          icon={<FileText className="h-8 w-8" />}
          title="No PDF yet"
          description="The Draft PDF is built from the latest calculation: summary, entity results and the 1040."
        />
      ) : (
        <Card title="Versions" padded={false}>
          <table className="table-base">
            <thead>
              <tr>
                <th>Version</th>
                <th>Generated</th>
                <th>Status</th>
                <th className="w-0">
                  <span className="sr-only">Download</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((d) => {
                const s = STATUS[d.status] ?? {
                  label: d.status,
                  tone: "neutral" as const,
                };
                return (
                  <tr key={d.id}>
                    <td className="font-medium">Draft v{d.version}</td>
                    <td>{dateTime(d.created_at)}</td>
                    <td>
                      <Badge tone={s.tone}>
                        {d.status === "queued" && (
                          <Loader2
                            className="h-3 w-3 animate-spin"
                            aria-hidden
                          />
                        )}
                        {s.label}
                      </Badge>
                      {d.error && (
                        <p className="mt-1 text-xs text-rose-700">{d.error}</p>
                      )}
                    </td>
                    <td>
                      {d.status === "ready" && (
                        <Button
                          variant="ghost"
                          size="sm"
                          loading={busy === d.id}
                          icon={<Download className="h-4 w-4" />}
                          onClick={() => void get_(d)}
                        >
                          Download
                        </Button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Card>
      )}
    </StepPage>
  );
}
