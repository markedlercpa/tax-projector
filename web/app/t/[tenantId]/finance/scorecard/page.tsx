"use client";

import { Pencil, Plus, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import ConfirmDialog, { type ConfirmRequest } from "@/components/ConfirmDialog";
import { useFinance } from "@/components/finance/FinanceContext";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  Field,
  Input,
  Modal,
  Select,
  Spinner,
  Tabs,
  cx,
} from "@/components/ui";
import { del, get, patch, post, put } from "@/lib/api";
import {
  type Metric,
  type ScoreRow,
  type Scorecard,
  fmtUnit,
  monthLabel,
  shortDate,
} from "@/lib/finance";
import { friendly } from "@/lib/format";

const UNITS: Record<string, string> = {
  number: "Number",
  usd: "Dollars",
  pct: "Percent",
  ratio: "Ratio",
  days: "Days",
  months: "Months",
};

export default function ScorecardPage() {
  const { base, entityId, overview } = useFinance();
  const canEdit = overview!.can_edit;
  const [grain, setGrain] = useState<"weekly" | "monthly">("weekly");
  const [sc, setSc] = useState<Scorecard | null>(null);
  const [metrics, setMetrics] = useState<Metric[]>([]);
  const [edit, setEdit] = useState<ScoreRow | "new" | null>(null);
  const [cell, setCell] = useState<{
    row: ScoreRow;
    period: string;
    value: string;
  } | null>(null);
  const [confirmReq, setConfirmReq] = useState<ConfirmRequest | null>(null);

  const load = useCallback(async () => {
    try {
      setSc(
        await get<Scorecard>(
          `${base}/finance/scorecard?grain=${grain}&entity_id=${entityId}&periods=13`,
        ),
      );
    } catch (e) {
      toast.error(friendly(e));
    }
  }, [base, grain, entityId]);
  useEffect(() => {
    void load();
  }, [load]);
  useEffect(() => {
    void get<Metric[]>(`${base}/finance/metrics`).then(setMetrics);
  }, [base]);

  async function saveCell() {
    if (!cell) return;
    try {
      const url = `${base}/finance/measurables/${cell.row.id}/values/${cell.period}`;
      if (cell.value.trim() === "") await del(url);
      else await put(url, { value: cell.value.trim().replace(/[$,%]/g, "") });
      setCell(null);
      await load();
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  return (
    <div className="space-y-4">
      <Card
        title="Scorecard"
        description="EOS-style measurables: one owner, one goal, a rolling 13-period view. Green on track, red off track. Book metrics fill in from the monthly books; activity measurables are entered each week."
        actions={
          canEdit && (
            <Button
              size="sm"
              icon={<Plus className="h-4 w-4" />}
              onClick={() => setEdit("new")}
            >
              Measurable
            </Button>
          )
        }
        padded={false}
      >
        <div className="px-5 pt-3">
          <Tabs
            value={grain}
            onChange={setGrain}
            items={[
              { value: "weekly", label: "Weekly" },
              { value: "monthly", label: "Monthly" },
            ]}
          />
        </div>
        {!sc ? (
          <div className="p-5">
            <Spinner />
          </div>
        ) : sc.rows.length === 0 ? (
          <div className="p-5">
            <EmptyState
              title={`No ${grain} measurables`}
              description={
                grain === "weekly"
                  ? "Add the 5 to 15 activity numbers the leadership team reviews each week."
                  : "Add book metrics like revenue, gross margin, cash runway or DSO with a goal."
              }
            />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1100px] text-xs tabular-nums">
              <thead>
                <tr className="border-b bg-slate-50 text-slate-500">
                  <th className="sticky left-0 bg-slate-50 px-3 py-2 text-left">
                    Measurable
                  </th>
                  <th className="px-2 text-left">Owner</th>
                  <th className="px-2 text-right">Goal</th>
                  {sc.columns.map((c) => (
                    <th key={c} className="px-2 text-right">
                      {grain === "weekly" ? shortDate(c) : monthLabel(c)}
                    </th>
                  ))}
                  <th className="px-2 text-right">On track</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {sc.rows.map((r) => (
                  <tr
                    key={r.id}
                    className={cx(
                      "border-b border-slate-100",
                      !r.active && "opacity-50",
                    )}
                  >
                    <td className="sticky left-0 bg-white px-3 py-2 text-sm">
                      {r.title}
                      {r.source === "auto" && (
                        <span className="ml-1">
                          <Badge tone="info">Books</Badge>
                        </span>
                      )}
                    </td>
                    <td className="px-2 text-slate-600">{r.owner}</td>
                    <td className="px-2 text-right text-slate-600">
                      {r.goal !== null
                        ? `${r.op} ${fmtUnit(r.goal, r.unit)}`
                        : ""}
                    </td>
                    {r.cells.map((c) => (
                      <td
                        key={c.period_end}
                        className={cx(
                          "px-2 py-2 text-right",
                          c.status === "on" && "bg-emerald-50 text-emerald-800",
                          c.status === "off" && "bg-rose-50 text-rose-700",
                        )}
                      >
                        {r.source === "manual" && canEdit ? (
                          <button
                            className="w-full text-right hover:underline"
                            onClick={() =>
                              setCell({
                                row: r,
                                period: c.period_end,
                                value: c.value ? String(Number(c.value)) : "",
                              })
                            }
                          >
                            {c.value ? (
                              fmtUnit(c.value, r.unit)
                            ) : (
                              <span className="text-slate-300">enter</span>
                            )}
                          </button>
                        ) : (
                          fmtUnit(c.value, r.unit)
                        )}
                      </td>
                    ))}
                    <td className="px-2 text-right">
                      {r.on_track_pct === null ? "" : `${r.on_track_pct}%`}
                    </td>
                    <td className="whitespace-nowrap px-2 text-right">
                      {canEdit && (
                        <>
                          <Button
                            size="sm"
                            variant="ghost"
                            aria-label="Edit measurable"
                            onClick={() => setEdit(r)}
                          >
                            <Pencil className="h-3.5 w-3.5" />
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            aria-label="Delete measurable"
                            onClick={() =>
                              setConfirmReq({
                                title: `Delete "${r.title}"?`,
                                body: "The measurable and every value entered for it are removed.",
                                confirmLabel: "Delete",
                                run: async () => {
                                  await del(
                                    `${base}/finance/measurables/${r.id}`,
                                  );
                                  await load();
                                },
                              })
                            }
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </Button>
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {edit && (
        <MeasurableModal
          initial={edit === "new" ? null : edit}
          grain={grain}
          metrics={metrics}
          onClose={() => setEdit(null)}
          onSaved={() => {
            setEdit(null);
            void load();
          }}
        />
      )}
      <Modal
        open={!!cell}
        onOpenChange={(o) => !o && setCell(null)}
        title={
          cell
            ? `${cell.row.title}, ${grain === "weekly" ? `week ending ${cell.period}` : monthLabel(cell.period)}`
            : ""
        }
        description="Leave blank to clear the value."
        footer={
          <>
            <Button variant="secondary" onClick={() => setCell(null)}>
              Cancel
            </Button>
            <Button onClick={() => void saveCell()}>Save</Button>
          </>
        }
      >
        <Field label="Value">
          <Input
            autoFocus
            value={cell?.value ?? ""}
            onChange={(e) =>
              cell && setCell({ ...cell, value: e.target.value })
            }
          />
        </Field>
      </Modal>
      <ConfirmDialog request={confirmReq} onClose={() => setConfirmReq(null)} />
    </div>
  );
}

function MeasurableModal({
  initial,
  grain,
  metrics,
  onClose,
  onSaved,
}: {
  initial: ScoreRow | null;
  grain: "weekly" | "monthly";
  metrics: Metric[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const { base, entityId } = useFinance();
  const [f, setF] = useState({
    title: initial?.title ?? "",
    owner: initial?.owner ?? "",
    source: initial?.source ?? (grain === "monthly" ? "auto" : "manual"),
    metric_key: initial?.metric_key ?? "revenue",
    unit: initial?.unit ?? "number",
    goal: initial?.goal ?? "",
    op: initial?.op ?? ">=",
    grain: initial?.grain ?? grain,
    active: initial?.active ?? true,
  });
  const [err, setErr] = useState("");
  async function run() {
    setErr("");
    try {
      if (initial) {
        await patch(`${base}/finance/measurables/${initial.id}`, {
          title: f.title,
          owner: f.owner,
          unit: f.unit,
          op: f.op,
          active: f.active,
          ...(f.goal.trim() ? { goal: f.goal } : { clear_goal: true }),
        });
      } else {
        await post(`${base}/finance/measurables`, {
          title: f.title,
          owner: f.owner,
          source: f.source,
          metric_key: f.source === "auto" ? f.metric_key : "",
          entity_id: f.source === "auto" ? entityId : null,
          unit: f.unit,
          goal: f.goal || null,
          op: f.op,
          grain: f.source === "auto" ? "monthly" : f.grain,
        });
      }
      onSaved();
    } catch (e) {
      setErr(friendly(e));
    }
  }
  const metric = metrics.find((m) => m.key === f.metric_key);
  return (
    <Modal
      open
      onOpenChange={(o) => !o && onClose()}
      title={initial ? "Edit measurable" : "Add a measurable"}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={run} disabled={!f.title.trim()}>
            Save
          </Button>
        </>
      }
    >
      {err && <Alert tone="bad">{err}</Alert>}
      {!initial && (
        <Field label="Source">
          <Select
            value={f.source}
            onChange={(e) =>
              setF({ ...f, source: e.target.value as "auto" | "manual" })
            }
          >
            <option value="auto">From the books (monthly)</option>
            <option value="manual">Entered by the owner</option>
          </Select>
        </Field>
      )}
      {f.source === "auto" && !initial && (
        <Field label="Metric" hint={metric?.definition}>
          <Select
            value={f.metric_key}
            onChange={(e) => {
              const m = metrics.find((x) => x.key === e.target.value);
              setF({
                ...f,
                metric_key: e.target.value,
                title: f.title || m?.label || "",
                op: m && m.direction < 0 ? "<=" : ">=",
              });
            }}
          >
            {metrics.map((m) => (
              <option key={m.key} value={m.key}>
                {m.label}
              </option>
            ))}
          </Select>
        </Field>
      )}
      <Field label="Measurable">
        <Input
          value={f.title}
          onChange={(e) => setF({ ...f, title: e.target.value })}
          placeholder="New appointments set"
        />
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Owner">
          <Input
            value={f.owner}
            onChange={(e) => setF({ ...f, owner: e.target.value })}
          />
        </Field>
        {f.source === "manual" && !initial && (
          <Field label="Frequency">
            <Select
              value={f.grain}
              onChange={(e) =>
                setF({ ...f, grain: e.target.value as "weekly" | "monthly" })
              }
            >
              <option value="weekly">Weekly</option>
              <option value="monthly">Monthly</option>
            </Select>
          </Field>
        )}
        <Field label="Goal">
          <div className="flex gap-2">
            <Select
              value={f.op}
              onChange={(e) =>
                setF({ ...f, op: e.target.value as ">=" | "<=" | "=" })
              }
              className="w-20"
            >
              <option value=">=">at least</option>
              <option value="<=">at most</option>
              <option value="=">exactly</option>
            </Select>
            <Input
              value={f.goal}
              onChange={(e) => setF({ ...f, goal: e.target.value })}
            />
          </div>
        </Field>
        <Field label="Unit">
          <Select
            value={f.unit}
            onChange={(e) => setF({ ...f, unit: e.target.value })}
          >
            {Object.entries(UNITS).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      {initial && (
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={f.active}
            onChange={(e) => setF({ ...f, active: e.target.checked })}
          />{" "}
          Active
        </label>
      )}
    </Modal>
  );
}
