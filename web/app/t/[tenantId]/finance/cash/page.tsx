"use client";

import { Pencil, Plus, Trash2, Upload } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import CashChart from "@/components/finance/CashChart";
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
  Stat,
  cx,
} from "@/components/ui";
import { ApiError, get, put } from "@/lib/api";
import {
  type Cash13,
  type CashLine,
  type CashModel,
  shortDate,
} from "@/lib/finance";
import { friendly, money, usd } from "@/lib/format";

const SCHEDULES: Record<string, string> = {
  once: "Once",
  weekly: "Weekly",
  biweekly: "Every two weeks",
  semimonthly: "15th and last day",
  monthly: "Monthly",
  quarterly: "Quarterly",
  weeks: "Spread over weeks",
};

function describe(l: CashLine): string {
  const s = l.sched;
  switch (s.type) {
    case "once":
      return `Once on ${String(s.date ?? "")}`;
    case "monthly":
      return `Monthly on day ${String(s.day ?? "last")}${s.lag_days ? `, ${String(s.lag_days)} days later` : ""}`;
    case "weeks":
      return `Weeks ${String(s.from)} to ${String(s.to)}`;
    case "quarterly":
      return `Quarterly (${(s.months as number[] | undefined)?.join(", ") ?? "1, 4, 7, 10"}) on day ${String(s.day ?? "last")}`;
    case "biweekly":
      return `Every two weeks from ${String(s.anchor ?? "")}`;
    default:
      return SCHEDULES[s.type] ?? s.type;
  }
}

export default function CashPage() {
  const { eBase, overview } = useFinance();
  const canEdit = overview!.can_edit;
  const [data, setData] = useState<Cash13 | null>(null);
  const [lineEdit, setLineEdit] = useState<{
    index: number;
    line: CashLine;
  } | null>(null);
  const [srcOpen, setSrcOpen] = useState<"" | "ar" | "ap" | "billings">("");
  const [ovOpen, setOvOpen] = useState(false);
  const [expand, setExpand] = useState<Record<string, boolean>>({});
  const [settings, setSettings] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    try {
      const d = await get<Cash13>(`${eBase}/cash13`);
      setData(d);
      setSettings(d.model.settings);
    } catch (e) {
      toast.error(friendly(e));
    }
  }, [eBase]);
  useEffect(() => {
    void load();
  }, [load]);

  async function saveModel(model: CashModel, text: string) {
    try {
      const log = [
        ...(model.log ?? []),
        { at: new Date().toISOString(), by: "", text },
      ].slice(-200);
      const d = await put<Cash13>(`${eBase}/cash13`, {
        model: { ...model, log },
      });
      setData(d);
      setSettings(d.model.settings);
      toast.success("Saved");
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  if (!data) return <Spinner />;
  const f = data.forecast;
  const m = data.model;

  return (
    <div className="space-y-6">
      {data.error && <Alert tone="bad">{data.error}</Alert>}
      {f && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Stat
              label="Beginning cash"
              value={usd(f.summary.beginning_cash)}
              hint={`As of ${f.as_of}`}
            />
            <Stat
              label="Week 13 ending cash"
              value={usd(f.summary.week13_end)}
              emphasis
            />
            <Stat
              label="Low point"
              value={usd(f.summary.low)}
              hint={`Week ${f.summary.low_week}, ${f.summary.low_date}`}
            />
            <Stat
              label="Below minimum"
              value={
                f.summary.first_breach_week
                  ? `Week ${f.summary.first_breach_week}`
                  : "Never"
              }
              hint={`Minimum ${usd(f.summary.min_cash)}${Number(f.loc_available[0] ?? 0) ? ` · LOC available ${usd(f.loc_available[0])}` : ""}`}
            />
          </div>
          <Card title="Ending cash by week">
            <CashChart
              ends={f.week_ends}
              ending={f.ending}
              minCash={f.summary.min_cash}
            />
          </Card>
          <Card title="13-week cash flow" padded={false}>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[1100px] text-xs tabular-nums">
                <thead>
                  <tr className="border-b bg-slate-50 text-slate-500">
                    <th className="sticky left-0 bg-slate-50 px-3 py-2 text-left">
                      Week ending
                    </th>
                    {f.week_ends.map((w, i) => (
                      <th key={w} className="px-2 text-right">
                        <div>Wk {i + 1}</div>
                        <div className="font-normal">{shortDate(w)}</div>
                      </th>
                    ))}
                    <th className="px-3 text-right">Total</th>
                  </tr>
                </thead>
                <tbody>
                  <Row label="Beginning cash" vals={f.beginning} bold />
                  {(["receipts", "disbursements", "financing"] as const).map(
                    (sec) => {
                      const cats = f.categories.filter(
                        (c) => c.section === sec,
                      );
                      if (!cats.length && sec === "financing") return null;
                      const tot =
                        sec === "receipts"
                          ? f.receipts
                          : sec === "disbursements"
                            ? f.disbursements
                            : f.financing;
                      return [
                        <tr key={sec} className="bg-slate-50/60">
                          <td
                            colSpan={f.week_ends.length + 2}
                            className="sticky left-0 px-3 py-1.5 font-semibold uppercase tracking-wide text-slate-500"
                          >
                            {sec}
                          </td>
                        </tr>,
                        ...cats.flatMap((c) => [
                          <Row
                            key={c.category}
                            label={
                              <button
                                className="hover:underline"
                                onClick={() =>
                                  setExpand({
                                    ...expand,
                                    [c.category]: !expand[c.category],
                                  })
                                }
                              >
                                {expand[c.category] ? "▾" : "▸"} {c.category}
                              </button>
                            }
                            vals={c.weeks}
                            total={c.total}
                          />,
                          ...(expand[c.category]
                            ? c.items.map((it) => (
                                <Row
                                  key={`${c.category}-${it.name}-${it.src}`}
                                  label={
                                    <span title={it.refs.join(", ")}>
                                      {it.name}
                                    </span>
                                  }
                                  vals={it.weeks}
                                  total={it.total}
                                  sub
                                />
                              ))
                            : []),
                        ]),
                        <Row
                          key={`${sec}-t`}
                          label={`Total ${sec}`}
                          vals={tot}
                          bold
                        />,
                      ];
                    },
                  )}
                  <tr className="border-t-2 border-slate-300 font-semibold">
                    <td className="sticky left-0 bg-white px-3 py-2">
                      Ending cash
                    </td>
                    {f.ending.map((v, i) => (
                      <td
                        key={i}
                        className={cx(
                          "px-2 text-right",
                          Number(v) < Number(f.summary.min_cash) &&
                            "bg-rose-50 text-rose-700",
                        )}
                      >
                        {money(v)}
                      </td>
                    ))}
                    <td />
                  </tr>
                  {f.loc_available.some((v) => Number(v) !== 0) && (
                    <Row
                      label="Line of credit available"
                      vals={f.loc_available}
                    />
                  )}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card
          title="Settings"
          description="Beginning cash defaults to month-end cash per books. Update it to the bank balance on the as-of date."
          actions={
            canEdit && (
              <Button
                size="sm"
                onClick={() =>
                  void saveModel({ ...m, settings }, "Settings updated")
                }
              >
                Save
              </Button>
            )
          }
        >
          <div className="grid grid-cols-2 gap-3">
            {[
              ["as_of", "As of", "date"],
              ["beg_cash", "Beginning cash", "text"],
              ["min_cash", "Minimum cash floor", "text"],
              ["loc_balance", "Line of credit balance", "text"],
              ["loc_limit", "Line of credit limit", "text"],
            ].map(([k, label, type]) => (
              <Field key={k} label={label!}>
                <Input
                  type={type}
                  value={settings[k!] ?? ""}
                  disabled={!canEdit}
                  onChange={(e) =>
                    setSettings({ ...settings, [k!]: e.target.value })
                  }
                />
              </Field>
            ))}
          </div>
        </Card>

        <Card
          title="Open items"
          description="A/R and A/P aging load with each QuickBooks pull. For non-QuickBooks clients, import them here."
        >
          <table className="w-full text-sm">
            <tbody>
              {(
                [
                  ["ar", "Open A/R"],
                  ["ap", "Open A/P"],
                  ["billings", "Scheduled billings not yet invoiced"],
                ] as const
              ).map(([k, label]) => (
                <tr key={k} className="border-b border-slate-100">
                  <td className="py-2">{label}</td>
                  <td className="text-right text-slate-500">
                    {data.sources.counts[k] ?? 0} items
                  </td>
                  <td className="px-3 text-right tabular-nums">
                    {usd(data.sources.totals[k])}
                  </td>
                  <td className="text-right">
                    {canEdit && (
                      <Button
                        size="sm"
                        variant="ghost"
                        icon={<Upload className="h-3.5 w-3.5" />}
                        onClick={() => setSrcOpen(k)}
                      >
                        Import
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-2 text-xs text-slate-500">
            Aging as of {data.sources.as_of ?? "not loaded"}{" "}
            {data.sources.source && `(${data.sources.source})`}
          </p>
        </Card>
      </div>

      <Card
        title="Recurring and planned cash lines"
        description="Payroll, rent, debt service, taxes, owner draws and anything not in A/R or A/P. Negative amounts are cash out."
        padded={false}
        actions={
          canEdit && (
            <Button
              size="sm"
              icon={<Plus className="h-4 w-4" />}
              onClick={() =>
                setLineEdit({
                  index: -1,
                  line: {
                    id: `line-${Date.now()}`,
                    category: "",
                    amount: "",
                    sched: { type: "monthly", day: "last" },
                  },
                })
              }
            >
              Line
            </Button>
          )
        }
      >
        {m.lines.length === 0 ? (
          <div className="p-5">
            <EmptyState
              title="No lines yet"
              description="Add payroll, rent and other recurring cash flows."
            />
          </div>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b text-left text-xs uppercase text-slate-500">
                <th className="px-5 py-2">Category</th>
                <th>Schedule</th>
                <th className="text-right">Amount</th>
                <th className="text-right">Cap</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {m.lines.map((l, i) => (
                <tr
                  key={l.id}
                  className={cx(
                    "border-b border-slate-100",
                    l.active === false && "text-slate-400",
                  )}
                >
                  <td className="px-5 py-2">
                    {l.category}
                    {l.label && l.label !== l.category && (
                      <span className="text-slate-500"> · {l.label}</span>
                    )}
                    {l.section === "financing" && (
                      <Badge tone="info">Financing</Badge>
                    )}
                  </td>
                  <td className="text-slate-600">{describe(l)}</td>
                  <td className="text-right tabular-nums">{money(l.amount)}</td>
                  <td className="text-right tabular-nums">
                    {l.cap ? money(l.cap) : ""}
                  </td>
                  <td className="pr-3 text-right">
                    {canEdit && (
                      <>
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-label="Edit line"
                          onClick={() => setLineEdit({ index: i, line: l })}
                        >
                          <Pencil className="h-3.5 w-3.5" />
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-label="Delete line"
                          onClick={() =>
                            void saveModel(
                              {
                                ...m,
                                lines: m.lines.filter((_, j) => j !== i),
                              },
                              `Removed line ${l.category}`,
                            )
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
        )}
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card
          title="Overrides"
          description="Adjust a single customer, vendor or billing: exclude it, move its date, change the amount or spread it."
          actions={
            canEdit && (
              <Button
                size="sm"
                variant="secondary"
                icon={<Plus className="h-4 w-4" />}
                onClick={() => setOvOpen(true)}
              >
                Override
              </Button>
            )
          }
        >
          {(m.overrides as Override[]).length === 0 ? (
            <p className="text-sm text-slate-500">None.</p>
          ) : (
            <ul className="space-y-2 text-sm">
              {(m.overrides as Override[]).map((o, i) => (
                <li key={i} className="flex items-start justify-between gap-2">
                  <span>
                    <Badge>{o.target.toUpperCase()}</Badge>{" "}
                    {Object.values(o.match).join(" / ")}: {describeSet(o.set)}
                    {o.note && (
                      <span className="text-slate-500"> ({o.note})</span>
                    )}
                  </span>
                  {canEdit && (
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label="Remove override"
                      onClick={() =>
                        void saveModel(
                          {
                            ...m,
                            overrides: m.overrides.filter((_, j) => j !== i),
                          },
                          "Removed an override",
                        )
                      }
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card
          title="Not in this forecast"
          description="Items left out, with the reason. Held-back A/R stays on the books."
        >
          {!f || f.excluded.length === 0 ? (
            <p className="text-sm text-slate-500">Nothing excluded.</p>
          ) : (
            <ul className="max-h-64 space-y-1 overflow-y-auto text-xs">
              {f.excluded.map((x, i) => (
                <li key={i} className="flex justify-between gap-2">
                  <span>
                    {x.name}{" "}
                    <span className="text-slate-500">({x.reason})</span>
                  </span>
                  <span className="tabular-nums">{money(x.amount)}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
      {(m.log ?? []).length > 0 && (
        <Card title="Change log">
          <ul className="space-y-1 text-xs text-slate-600">
            {[...(m.log ?? [])]
              .reverse()
              .slice(0, 20)
              .map((l, i) => (
                <li key={i}>
                  {new Date(l.at).toLocaleString()}: {l.text}
                </li>
              ))}
          </ul>
        </Card>
      )}
      <p className="text-xs text-slate-500">{data.note}</p>

      {lineEdit && (
        <LineModal
          initial={lineEdit.line}
          onClose={() => setLineEdit(null)}
          onSave={(line) => {
            const lines = [...m.lines];
            if (lineEdit.index < 0) lines.push(line);
            else lines[lineEdit.index] = line;
            setLineEdit(null);
            void saveModel(
              { ...m, lines },
              `${lineEdit.index < 0 ? "Added" : "Edited"} line ${line.category}`,
            );
          }}
        />
      )}
      <SourceModal
        kind={srcOpen}
        onClose={() => setSrcOpen("")}
        onSaved={setData}
      />
      <OverrideModal
        open={ovOpen}
        onClose={() => setOvOpen(false)}
        onSave={(o) => {
          setOvOpen(false);
          void saveModel(
            { ...m, overrides: [...m.overrides, o] },
            `Override on ${Object.values(o.match).join(" / ")}`,
          );
        }}
      />
    </div>
  );
}

type Override = {
  at?: string;
  target: "ar" | "ap" | "billings";
  match: Record<string, string>;
  set: Record<string, unknown>;
  note: string;
};

function describeSet(s: Record<string, unknown>): string {
  if (s.exclude) return "excluded";
  if (s.date) return `moved to ${String(s.date)}`;
  if (s.weeks) return `spread over weeks ${(s.weeks as number[]).join(" to ")}`;
  if (s.amount) return `amount ${String(s.amount)}`;
  if (s.pct) return `${Number(s.pct) * 100}% collected`;
  if (s.exclude_from) return `excluded from ${String(s.exclude_from)}`;
  return "";
}

function Row({
  label,
  vals,
  total,
  bold,
  sub,
}: {
  label: React.ReactNode;
  vals: string[];
  total?: string;
  bold?: boolean;
  sub?: boolean;
}) {
  return (
    <tr
      className={cx(
        "border-b border-slate-100",
        bold && "font-semibold",
        sub && "text-slate-500",
      )}
    >
      <td className={cx("sticky left-0 bg-white px-3 py-1.5", sub && "pl-8")}>
        {label}
      </td>
      {vals.map((v, i) => (
        <td key={i} className="px-2 text-right">
          {Number(v) === 0 ? "" : money(v)}
        </td>
      ))}
      <td className="px-3 text-right">
        {total !== undefined ? money(total) : ""}
      </td>
    </tr>
  );
}

function LineModal({
  initial,
  onClose,
  onSave,
}: {
  initial: CashLine;
  onClose: () => void;
  onSave: (l: CashLine) => void;
}) {
  const [l, setL] = useState<CashLine>(initial);
  const s = l.sched;
  const setS = (patch: Record<string, unknown>) =>
    setL({ ...l, sched: { ...s, ...patch } as CashLine["sched"] });
  const ok =
    l.category.trim() && l.amount.trim() && !Number.isNaN(Number(l.amount));
  return (
    <Modal
      open
      onOpenChange={(o) => !o && onClose()}
      title={initial.category ? "Edit line" : "Add a cash line"}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={!ok} onClick={() => onSave(l)}>
            Save
          </Button>
        </>
      }
    >
      <div className="grid grid-cols-2 gap-3">
        <Field label="Category">
          <Input
            value={l.category}
            onChange={(e) => setL({ ...l, category: e.target.value })}
            placeholder="Payroll"
          />
        </Field>
        <Field label="Label (optional)">
          <Input
            value={l.label ?? ""}
            onChange={(e) => setL({ ...l, label: e.target.value })}
          />
        </Field>
        <Field label="Amount per payment" hint="Negative for cash out.">
          <Input
            value={l.amount}
            onChange={(e) => setL({ ...l, amount: e.target.value })}
            placeholder="-25000"
          />
        </Field>
        <Field
          label="Cap (optional)"
          hint="Stops paying once this total is reached."
        >
          <Input
            value={l.cap ?? ""}
            onChange={(e) => setL({ ...l, cap: e.target.value || undefined })}
          />
        </Field>
        <Field label="Section">
          <Select
            value={l.section ?? ""}
            onChange={(e) =>
              setL({ ...l, section: e.target.value || undefined })
            }
          >
            <option value="">Operating (by sign)</option>
            <option value="financing">Financing (loans, line of credit)</option>
          </Select>
        </Field>
        <Field label="Schedule">
          <Select
            value={s.type}
            onChange={(e) => setL({ ...l, sched: { type: e.target.value } })}
          >
            {Object.entries(SCHEDULES).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </Select>
        </Field>
        {s.type === "once" && (
          <Field label="Date">
            <Input
              type="date"
              value={String(s.date ?? "")}
              onChange={(e) => setS({ date: e.target.value })}
            />
          </Field>
        )}
        {(s.type === "monthly" || s.type === "quarterly") && (
          <Field label="Day of month" hint="1 to 28, or last">
            <Input
              value={String(s.day ?? "last")}
              onChange={(e) =>
                setS({
                  day:
                    e.target.value === "last"
                      ? "last"
                      : Number(e.target.value) || "last",
                })
              }
            />
          </Field>
        )}
        {s.type === "weekly" && (
          <Field label="Weekday">
            <Select
              value={String(s.weekday ?? 5)}
              onChange={(e) => setS({ weekday: Number(e.target.value) })}
            >
              {[
                "Sunday",
                "Monday",
                "Tuesday",
                "Wednesday",
                "Thursday",
                "Friday",
                "Saturday",
              ].map((d, i) => (
                <option key={d} value={i}>
                  {d}
                </option>
              ))}
            </Select>
          </Field>
        )}
        {s.type === "biweekly" && (
          <Field label="A pay date">
            <Input
              type="date"
              value={String(s.anchor ?? "")}
              onChange={(e) => setS({ anchor: e.target.value })}
            />
          </Field>
        )}
        {s.type === "weeks" && (
          <>
            <Field label="From week">
              <Input
                type="number"
                min={1}
                max={13}
                value={String(s.from ?? 1)}
                onChange={(e) => setS({ from: Number(e.target.value) })}
              />
            </Field>
            <Field label="To week">
              <Input
                type="number"
                min={1}
                max={13}
                value={String(s.to ?? 13)}
                onChange={(e) => setS({ to: Number(e.target.value) })}
              />
            </Field>
          </>
        )}
        {["monthly", "semimonthly", "quarterly"].includes(s.type) && (
          <Field
            label="Days after (lag)"
            hint="Weekend dates move back to Friday."
          >
            <Input
              type="number"
              min={0}
              value={String(s.lag_days ?? 0)}
              onChange={(e) => setS({ lag_days: Number(e.target.value) })}
            />
          </Field>
        )}
        {s.type !== "once" && s.type !== "weeks" && (
          <Field label="Starts (optional)">
            <Input
              type="date"
              value={String(s.start ?? "")}
              onChange={(e) => setS({ start: e.target.value || undefined })}
            />
          </Field>
        )}
        <Field label="Ends (optional)">
          <Input
            type="date"
            value={l.end ?? ""}
            onChange={(e) => setL({ ...l, end: e.target.value || undefined })}
          />
        </Field>
      </div>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={l.active !== false}
          onChange={(e) => setL({ ...l, active: e.target.checked })}
        />{" "}
        Active
      </label>
    </Modal>
  );
}

function parseCsv(text: string): Record<string, string>[] {
  const lines = text.trim().split(/\r?\n/);
  const split = (row: string) => {
    const out: string[] = [];
    let cur = "";
    let q = false;
    for (const ch of row) {
      if (ch === '"') q = !q;
      else if (ch === "," && !q) {
        out.push(cur);
        cur = "";
      } else cur += ch;
    }
    out.push(cur);
    return out.map((c) => c.trim());
  };
  const head = split(lines[0] ?? "").map((h) => h.toLowerCase());
  return lines
    .slice(1)
    .filter(Boolean)
    .map((r) => {
      const cells = split(r);
      return Object.fromEntries(head.map((h, i) => [h, cells[i] ?? ""]));
    });
}

function SourceModal({
  kind,
  onClose,
  onSaved,
}: {
  kind: "" | "ar" | "ap" | "billings";
  onClose: () => void;
  onSaved: (d: Cash13) => void;
}) {
  const { eBase } = useFinance();
  const [csv, setCsv] = useState("");
  const [asOf, setAsOf] = useState(new Date().toISOString().slice(0, 10));
  const [err, setErr] = useState("");
  const [details, setDetails] = useState<string[]>([]);
  const billing = kind === "billings";
  async function run() {
    setErr("");
    setDetails([]);
    const rows = parseCsv(csv).map((r) => ({
      name: r.name ?? r.customer ?? r.vendor ?? "",
      ref: r.ref ?? r.num ?? r.invoice ?? "",
      due: (r.due ?? r["due date"] ?? "").replace(
        /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/,
        (_m, mo, d, y) => `${y}-${mo.padStart(2, "0")}-${d.padStart(2, "0")}`,
      ),
      date: r.date ?? "",
      amount: (r.amount ?? r["open balance"] ?? "").replace(/[$,]/g, ""),
      ...(billing
        ? {
            autopay: ["yes", "true", "y", "1"].includes(
              (r.autopay ?? "").toLowerCase(),
            ),
          }
        : {}),
    }));
    try {
      onSaved(
        await put<Cash13>(`${eBase}/cash13/sources`, {
          as_of: asOf,
          [kind]: rows,
        }),
      );
      setCsv("");
      onClose();
    } catch (e) {
      setErr(friendly(e));
      if (e instanceof ApiError) setDetails(e.details);
    }
  }
  return (
    <Modal
      open={!!kind}
      onOpenChange={(o) => !o && onClose()}
      title={`Import ${kind === "ar" ? "open A/R" : kind === "ap" ? "open A/P" : "scheduled billings"}`}
      description={
        billing
          ? "Columns: Name, Date (billing date), Amount, Autopay (yes/no). Replaces the current list."
          : "Columns: Name, Ref, Due, Amount (open balance). Replaces the current list."
      }
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={!csv.trim()} onClick={run}>
            Import
          </Button>
        </>
      }
    >
      {err && (
        <Alert tone="bad">
          {err}
          {details.length > 0 && (
            <ul className="mt-1 list-disc pl-4 text-xs">
              {details.map((d) => (
                <li key={d}>{d}</li>
              ))}
            </ul>
          )}
        </Alert>
      )}
      {!billing && (
        <Field label="Aging as of">
          <Input
            type="date"
            value={asOf}
            onChange={(e) => setAsOf(e.target.value)}
          />
        </Field>
      )}
      <Field label="CSV file">
        <Input
          type="file"
          accept=".csv,text/csv"
          onChange={async (e) => {
            const f = e.target.files?.[0];
            if (f) setCsv(await f.text());
          }}
        />
      </Field>
      <Field label="Or paste CSV">
        <textarea
          className="block h-36 w-full rounded-md border border-slate-300 p-2 font-mono text-xs"
          value={csv}
          onChange={(e) => setCsv(e.target.value)}
        />
      </Field>
    </Modal>
  );
}

function OverrideModal({
  open,
  onClose,
  onSave,
}: {
  open: boolean;
  onClose: () => void;
  onSave: (o: Override) => void;
}) {
  const [f, setF] = useState({
    target: "ar",
    by: "name",
    match: "",
    action: "exclude",
    value: "",
    from: "1",
    to: "4",
    note: "",
  });
  function build(): Override {
    const set: Record<string, unknown> =
      f.action === "exclude"
        ? { exclude: true }
        : f.action === "date"
          ? { date: f.value }
          : f.action === "amount"
            ? { amount: f.value }
            : f.action === "pct"
              ? { pct: String(Number(f.value) / 100) }
              : f.action === "weeks"
                ? { weeks: [Number(f.from), Number(f.to)] }
                : { exclude_from: f.value };
    return {
      at: new Date().toISOString(),
      target: f.target as Override["target"],
      match: { [f.by]: f.match },
      set,
      note: f.note,
    };
  }
  return (
    <Modal
      open={open}
      onOpenChange={(o) => !o && onClose()}
      title="Add an override"
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={!f.match.trim()} onClick={() => onSave(build())}>
            Add
          </Button>
        </>
      }
    >
      <div className="grid grid-cols-2 gap-3">
        <Field label="Applies to">
          <Select
            value={f.target}
            onChange={(e) => setF({ ...f, target: e.target.value })}
          >
            <option value="ar">Open A/R</option>
            <option value="ap">Open A/P</option>
            <option value="billings">Scheduled billings</option>
          </Select>
        </Field>
        <Field label="Match on">
          <Select
            value={f.by}
            onChange={(e) => setF({ ...f, by: e.target.value })}
          >
            <option value="name">Name contains</option>
            <option value="ref">Reference number</option>
            <option value="id">Item id</option>
          </Select>
        </Field>
        <Field label="Value to match">
          <Input
            value={f.match}
            onChange={(e) => setF({ ...f, match: e.target.value })}
          />
        </Field>
        <Field label="Change">
          <Select
            value={f.action}
            onChange={(e) => setF({ ...f, action: e.target.value })}
          >
            <option value="exclude">Exclude</option>
            <option value="date">Move to a date</option>
            <option value="amount">Set the amount</option>
            <option value="pct">Collect a percent</option>
            <option value="weeks">Spread over weeks</option>
            <option value="exclude_from">Exclude on or after a date</option>
          </Select>
        </Field>
        {["date", "exclude_from"].includes(f.action) && (
          <Field label="Date">
            <Input
              type="date"
              value={f.value}
              onChange={(e) => setF({ ...f, value: e.target.value })}
            />
          </Field>
        )}
        {["amount", "pct"].includes(f.action) && (
          <Field label={f.action === "pct" ? "Percent" : "Amount"}>
            <Input
              value={f.value}
              onChange={(e) => setF({ ...f, value: e.target.value })}
            />
          </Field>
        )}
        {f.action === "weeks" && (
          <>
            <Field label="From week">
              <Input
                type="number"
                min={1}
                max={13}
                value={f.from}
                onChange={(e) => setF({ ...f, from: e.target.value })}
              />
            </Field>
            <Field label="To week">
              <Input
                type="number"
                min={1}
                max={13}
                value={f.to}
                onChange={(e) => setF({ ...f, to: e.target.value })}
              />
            </Field>
          </>
        )}
      </div>
      <Field label="Why">
        <Input
          value={f.note}
          onChange={(e) => setF({ ...f, note: e.target.value })}
          placeholder="Customer disputing invoice"
        />
      </Field>
    </Modal>
  );
}
