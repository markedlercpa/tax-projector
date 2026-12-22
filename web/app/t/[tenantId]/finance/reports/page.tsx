"use client";

import { Eye, Printer, Save } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { useFinance } from "@/components/finance/FinanceContext";
import {
  Alert,
  Button,
  Card,
  EmptyState,
  Field,
  Select,
  Spinner,
} from "@/components/ui";
import { getText, put } from "@/lib/api";
import { monthLabel } from "@/lib/finance";
import { friendly } from "@/lib/format";

function isQuarterEnd(iso: string, fye: number): boolean {
  const m = Number(iso.slice(5, 7));
  const start = (fye % 12) + 1;
  return (((m - start) % 3) + 3) % 3 === 2;
}

export default function ReportsPage() {
  const { overview, eBase, reload } = useFinance();
  const o = overview!;
  const months = useMemo(
    () => [...o.periods].reverse().map((p) => p.period_end),
    [o.periods],
  );
  const quarters = useMemo(
    () => months.filter((m) => isQuarterEnd(m, o.entity.fye_month)),
    [months, o.entity.fye_month],
  );
  const [kind, setKind] = useState<"month" | "board">("month");
  const [period, setPeriod] = useState("");
  const [text, setText] = useState("");
  const [html, setHtml] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const frame = useRef<HTMLIFrameElement>(null);

  const options = kind === "month" ? months : quarters;
  useEffect(() => {
    if (!options.includes(period)) setPeriod(options[0] ?? "");
  }, [options, period]);
  useEffect(() => {
    setText(o.books.commentary?.[period] ?? "");
    setHtml("");
  }, [period, kind, o.books.commentary]);

  async function preview() {
    setBusy(true);
    setErr("");
    try {
      const url =
        kind === "month"
          ? `${eBase}/reports/month-end.html?period_end=${period}`
          : `${eBase}/reports/board-pack.html?quarter_end=${period}`;
      setHtml(await getText(url));
    } catch (e) {
      setErr(friendly(e));
    } finally {
      setBusy(false);
    }
  }

  async function saveCommentary() {
    try {
      await put(`${eBase}/commentary`, { period_end: period, text });
      toast.success("Commentary saved");
      await reload();
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  if (o.periods.length === 0)
    return (
      <EmptyState
        title="No months loaded"
        description="Load monthly books on the Books tab to build reports."
      />
    );

  return (
    <div className="grid gap-6 lg:grid-cols-[360px_1fr]">
      <Card title="Build a report">
        <div className="space-y-4">
          <Field label="Report">
            <Select
              value={kind}
              onChange={(e) => setKind(e.target.value as "month" | "board")}
            >
              <option value="month">Month-end financial report</option>
              <option value="board">Quarterly board pack</option>
            </Select>
          </Field>
          {options.length === 0 ? (
            <Alert tone="info">No fiscal quarter ends are loaded yet.</Alert>
          ) : (
            <Field label={kind === "month" ? "Month" : "Quarter ended"}>
              <Select
                value={period}
                onChange={(e) => setPeriod(e.target.value)}
              >
                {options.map((m) => (
                  <option key={m} value={m}>
                    {monthLabel(m)}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          <Field
            label={kind === "month" ? "Commentary" : "Management commentary"}
            hint="What drove the results, what changed, and what needs a decision. Printed on the report."
          >
            <textarea
              className="block h-48 w-full rounded-md border border-slate-300 p-2 text-sm"
              value={text}
              disabled={!o.can_edit}
              onChange={(e) => setText(e.target.value)}
            />
          </Field>
          <div className="flex flex-wrap gap-2">
            {o.can_edit && (
              <Button
                variant="secondary"
                icon={<Save className="h-4 w-4" />}
                onClick={() => void saveCommentary()}
                disabled={!period}
              >
                Save commentary
              </Button>
            )}
            <Button
              icon={<Eye className="h-4 w-4" />}
              onClick={() => void preview()}
              loading={busy}
              disabled={!period}
            >
              Preview
            </Button>
          </div>
          <p className="text-xs text-slate-500">
            Reports are drafts with a watermark. A qualified team member reviews
            every number before it goes to the client.
          </p>
        </div>
      </Card>
      <Card
        title="Preview"
        actions={
          html && (
            <Button
              size="sm"
              icon={<Printer className="h-4 w-4" />}
              onClick={() => frame.current?.contentWindow?.print()}
            >
              Print or save as PDF
            </Button>
          )
        }
      >
        {err && <Alert tone="bad">{err}</Alert>}
        {busy ? (
          <Spinner />
        ) : html ? (
          <iframe
            ref={frame}
            title="Report preview"
            srcDoc={html}
            sandbox="allow-same-origin allow-modals"
            className="h-[80vh] w-full rounded border border-slate-200 bg-white"
          />
        ) : (
          <p className="text-sm text-slate-500">
            Choose a report and select Preview.
          </p>
        )}
      </Card>
    </div>
  );
}
