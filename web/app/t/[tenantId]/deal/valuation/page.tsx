"use client";

import { Plus, Trash2 } from "lucide-react";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import ClientHeader from "@/components/client/ClientHeader";
import { useDeal } from "@/components/deal/useDeal";
import {
  Alert,
  Button,
  Card,
  Field,
  Input,
  Modal,
  Select,
  Spinner,
} from "@/components/ui";
import { del, get, post } from "@/lib/api";
import { dateOnly, friendly, money, usd } from "@/lib/format";

type Mark = {
  id: string;
  as_of: string;
  method: string;
  ebitda: string | null;
  multiple: string | null;
  enterprise_value: string;
  equity_value: string | null;
  source: string;
  note: string;
};
const METHODS: Record<string, string> = {
  multiple: "EBITDA multiple",
  loi: "LOI",
  offer: "Offer or IOI",
  appraisal: "Appraisal",
  other: "Other",
};

export default function Valuation() {
  const { tenantId } = useParams<{ tenantId: string }>();
  const { base, ws, error, canEdit } = useDeal(tenantId);
  const [rows, setRows] = useState<Mark[] | null>(null);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({
    as_of: new Date().toISOString().slice(0, 10),
    method: "multiple",
    ebitda: "",
    multiple: "",
    enterprise_value: "",
    equity_value: "",
    source: "",
    note: "",
  });
  const load = useCallback(async () => {
    try {
      setRows(await get<Mark[]>(`${base}/deal/valuations`));
    } catch (e) {
      toast.error(friendly(e));
    }
  }, [base]);
  useEffect(() => {
    void load();
  }, [load]);
  async function add(e: React.FormEvent) {
    e.preventDefault();
    const body = Object.fromEntries(
      Object.entries(form).map(([k, v]) => [k, v === "" ? null : v]),
    );
    try {
      await post(`${base}/deal/valuations`, {
        ...body,
        source: form.source,
        note: form.note,
      });
      setOpen(false);
      await load();
    } catch (err) {
      toast.error(friendly(err));
    }
  }
  return (
    <>
      <ClientHeader tenantId={tenantId} name={ws?.name} />
      <main className="mx-auto max-w-6xl space-y-6 px-4 py-8 sm:px-6">
        {error && <Alert tone="bad">{error}</Alert>}
        {!rows && !error && <Spinner />}
        {rows && (
          <>
            {rows.length > 1 && (
              <Card title="Enterprise value over time">
                <ValueChart rows={rows} />
              </Card>
            )}
            <Card
              title="Valuation marks"
              description="Each mark records a value view at a date: a multiple of EBITDA, an IOI or LOI, or an appraisal."
              actions={
                canEdit && (
                  <Button
                    size="sm"
                    icon={<Plus className="h-4 w-4" />}
                    onClick={() => setOpen(true)}
                  >
                    Add mark
                  </Button>
                )
              }
              padded={false}
            >
              <table className="w-full text-sm">
                <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
                  <tr>
                    <th className="px-5 py-2">Date</th>
                    <th className="px-3 py-2">Basis</th>
                    <th className="px-3 py-2 text-right">EBITDA</th>
                    <th className="px-3 py-2 text-right">Multiple</th>
                    <th className="px-3 py-2 text-right">Enterprise value</th>
                    <th className="px-3 py-2 text-right">Equity value</th>
                    <th className="px-3 py-2">Source</th>
                    <th className="w-10" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {rows.map((r) => (
                    <tr key={r.id}>
                      <td className="px-5 py-2">{dateOnly(r.as_of)}</td>
                      <td className="px-3 py-2">
                        {METHODS[r.method] ?? r.method}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {r.ebitda ? money(r.ebitda) : ""}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {r.multiple ? `${r.multiple}x` : ""}
                      </td>
                      <td className="px-3 py-2 text-right font-medium tabular-nums">
                        {money(r.enterprise_value)}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {r.equity_value ? money(r.equity_value) : ""}
                      </td>
                      <td className="px-3 py-2 text-slate-600">{r.source}</td>
                      <td className="px-2">
                        {canEdit && (
                          <button
                            aria-label="Delete mark"
                            className="text-slate-400 hover:text-rose-600"
                            onClick={() =>
                              void del(`${base}/deal/valuations/${r.id}`).then(
                                load,
                              )
                            }
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                  {rows.length === 0 && (
                    <tr>
                      <td colSpan={8} className="px-5 py-4 text-slate-500">
                        No marks yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </Card>
          </>
        )}
      </main>
      <Modal
        open={open}
        onOpenChange={setOpen}
        title="Add valuation mark"
        description="Enter an enterprise value, or EBITDA and a multiple."
        footer={
          <>
            <Button variant="secondary" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" form="val-form">
              Add
            </Button>
          </>
        }
      >
        <form
          id="val-form"
          onSubmit={add}
          className="grid gap-3 sm:grid-cols-2"
        >
          <Field label="As of" htmlFor="va">
            <Input
              id="va"
              type="date"
              required
              value={form.as_of}
              onChange={(e) => setForm({ ...form, as_of: e.target.value })}
            />
          </Field>
          <Field label="Basis" htmlFor="vm">
            <Select
              id="vm"
              value={form.method}
              onChange={(e) => setForm({ ...form, method: e.target.value })}
            >
              {Object.entries(METHODS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </Select>
          </Field>
          {(
            [
              ["ebitda", "EBITDA"],
              ["multiple", "Multiple"],
              ["enterprise_value", "Enterprise value"],
              ["equity_value", "Equity value"],
            ] as const
          ).map(([k, l]) => (
            <Field key={k} label={l} htmlFor={`v-${k}`}>
              <Input
                id={`v-${k}`}
                inputMode="decimal"
                value={form[k]}
                onChange={(e) => setForm({ ...form, [k]: e.target.value })}
              />
            </Field>
          ))}
          <Field label="Source" htmlFor="vs">
            <Input
              id="vs"
              value={form.source}
              onChange={(e) => setForm({ ...form, source: e.target.value })}
            />
          </Field>
          <Field label="Note" htmlFor="vn">
            <Input
              id="vn"
              value={form.note}
              onChange={(e) => setForm({ ...form, note: e.target.value })}
            />
          </Field>
        </form>
      </Modal>
    </>
  );
}

function ValueChart({ rows }: { rows: Mark[] }) {
  const vals = rows.map((r) => Number(r.enterprise_value));
  const hi = Math.max(...vals, 1);
  const W = 760;
  const H = 200;
  const pad = { l: 72, r: 8, t: 10, b: 24 };
  const iw = W - pad.l - pad.r;
  const ih = H - pad.t - pad.b;
  const bw = iw / vals.length;
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      className="h-52 w-full"
      role="img"
      aria-label="Enterprise value by mark"
    >
      {[0, 0.5, 1].map((f) => (
        <g key={f}>
          <line
            x1={pad.l}
            x2={W - pad.r}
            y1={pad.t + ih * (1 - f)}
            y2={pad.t + ih * (1 - f)}
            stroke="#e2e8f0"
          />
          <text
            x={pad.l - 6}
            y={pad.t + ih * (1 - f) + 4}
            textAnchor="end"
            fontSize="11"
            fill="#64748b"
          >
            {usd(hi * f)}
          </text>
        </g>
      ))}
      {rows.map((r, i) => {
        const v = vals[i] ?? 0;
        return (
          <g key={r.id}>
            <rect
              x={pad.l + i * bw + bw * 0.2}
              width={bw * 0.6}
              y={pad.t + ih * (1 - v / hi)}
              height={(ih * v) / hi}
              rx="3"
              fill="#2563eb"
            >
              <title>{`${dateOnly(r.as_of)}: ${usd(v)}`}</title>
            </rect>
            <text
              x={pad.l + i * bw + bw / 2}
              y={H - 6}
              textAnchor="middle"
              fontSize="11"
              fill="#64748b"
            >
              {dateOnly(r.as_of)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
