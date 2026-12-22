"use client";

import { Play } from "lucide-react";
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
  Select,
  Spinner,
  Stat,
} from "@/components/ui";
import { get, patch } from "@/lib/api";
import { friendly, money, usd } from "@/lib/format";
import type { Deal } from "@/lib/types";

type ExitOwner = {
  taxpayer_id: string;
  name: string;
  pct: string;
  proceeds: string;
  tax_on_exit: string;
  after_tax: string;
  ordinary_gain: string;
  capital_gain: string;
};
type Exit = {
  kind: string;
  price: string;
  tax_on_exit: string;
  corporate_tax: string;
  recapture_1245: string;
  unrecaptured_1250: string;
  goodwill_gain: string;
  owners: ExitOwner[];
  lines: { label: string; value: string }[];
  flags: string[];
};
type TaxOut = {
  plans: { plan_id: string; family: string; tax_year: number }[];
  inputs: Record<string, string | boolean>;
  results: Record<
    "asset" | "stock",
    { exit: Exit | null; rates_verified: boolean }
  > | null;
  message?: string;
  price?: string;
  note: string;
};

const FIELDS: [string, string, string][] = [
  ["year", "Sale year", "Defaults to the plan's tax year"],
  ["price", "Price", "Defaults to the headline price in deal terms"],
  [
    "selling_costs",
    "Selling costs",
    "Defaults to transaction costs in deal terms",
  ],
  [
    "equipment_value",
    "Allocation: equipment and intangibles",
    "Fair value; register assets otherwise",
  ],
  [
    "real_property_value",
    "Allocation: buildings and land",
    "Fair value; register assets otherwise",
  ],
  ["other_asset_basis", "Basis of other assets sold", ""],
];

export default function DealTax() {
  const { tenantId } = useParams<{ tenantId: string }>();
  const { base, deal, setDeal, ws, error, canEdit } = useDeal(tenantId);
  const [t, setT] = useState<TaxOut | null>(null);
  const [inp, setInp] = useState<Record<string, string | boolean>>({});
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    setBusy(true);
    try {
      setT(await get<TaxOut>(`${base}/deal/tax`));
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy(false);
    }
  }, [base]);
  useEffect(() => {
    void load();
  }, [load]);
  useEffect(() => {
    if (deal) setInp(deal.tax_inputs);
  }, [deal]);

  async function run() {
    try {
      const clean = Object.fromEntries(
        Object.entries(inp).filter(([, v]) => v !== ""),
      );
      setDeal(await patch<Deal>(`${base}/deal`, { tax_inputs: clean }));
      await load();
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  const a = t?.results?.asset.exit;
  const s = t?.results?.stock.exit;
  const after = (x?: Exit | null) =>
    x ? x.owners.reduce((n, o) => n + Number(o.after_tax), 0) : 0;
  return (
    <>
      <ClientHeader tenantId={tenantId} name={ws?.name} />
      <main className="mx-auto max-w-6xl space-y-6 px-4 py-8 sm:px-6">
        {error && <Alert tone="bad">{error}</Alert>}
        {!t && !error && <Spinner />}
        {t && deal && (
          <>
            <Alert tone="warn">
              {t.note} Allocation and the election (asset sale, Sec. 338(h)(10)
              or 336(e) deemed asset sale, or stock sale) are negotiated terms;
              confirm the facts before relying on either column. Escalate
              international, gift or estate questions to Maher.
            </Alert>
            {t.message && <Alert tone="info">{t.message}</Alert>}
            {deal.side === "sell" && (
              <Card
                title="Seller's tax on the sale"
                description="Runs the exit engine on the selling family's plan, once as an asset sale and once as a stock sale."
                actions={
                  canEdit && (
                    <Button
                      size="sm"
                      icon={<Play className="h-4 w-4" />}
                      loading={busy}
                      onClick={() => void run()}
                    >
                      Save and run
                    </Button>
                  )
                }
              >
                <div className="grid gap-3 sm:grid-cols-3">
                  <Field label="Selling family's plan" htmlFor="plan">
                    <Select
                      id="plan"
                      disabled={!canEdit}
                      value={String(inp.plan_id ?? "")}
                      onChange={(e) =>
                        setInp({ ...inp, plan_id: e.target.value })
                      }
                    >
                      <option value="">Choose a plan</option>
                      {t.plans.map((p) => (
                        <option key={p.plan_id} value={p.plan_id}>
                          {p.family} {p.tax_year}
                        </option>
                      ))}
                    </Select>
                  </Field>
                  {FIELDS.map(([k, l, h]) => (
                    <Field key={k} label={l} hint={h} htmlFor={`x-${k}`}>
                      <Input
                        id={`x-${k}`}
                        inputMode="decimal"
                        disabled={!canEdit}
                        value={String(inp[k] ?? "")}
                        onChange={(e) =>
                          setInp({ ...inp, [k]: e.target.value })
                        }
                      />
                    </Field>
                  ))}
                  <label className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      disabled={!canEdit}
                      checked={Boolean(inp.apply_qsbs)}
                      onChange={(e) =>
                        setInp({ ...inp, apply_qsbs: e.target.checked })
                      }
                    />
                    Apply the Sec. 1202 exclusion (C corporation stock only)
                  </label>
                </div>
              </Card>
            )}
            {a && s && (
              <>
                <div className="grid gap-4 sm:grid-cols-3">
                  <Stat
                    label="After-tax to owners, asset sale"
                    value={usd(after(a))}
                  />
                  <Stat
                    label="After-tax to owners, stock sale"
                    value={usd(after(s))}
                  />
                  <Stat
                    label="Stock sale advantage"
                    value={usd(after(s) - after(a))}
                    emphasis
                    hint="Positive favors the seller in a stock sale"
                  />
                </div>
                <div className="grid gap-6 lg:grid-cols-2">
                  {[a, s].map((x) => (
                    <Card
                      key={x.kind}
                      title={x.kind === "asset" ? "Asset sale" : "Stock sale"}
                      padded={false}
                    >
                      <table className="w-full text-sm">
                        <tbody className="divide-y divide-slate-100">
                          {x.lines.map((l) => (
                            <tr key={l.label}>
                              <td className="px-5 py-1.5 text-slate-600">
                                {l.label}
                              </td>
                              <td className="px-5 py-1.5 text-right tabular-nums">
                                {money(l.value)}
                              </td>
                            </tr>
                          ))}
                          {x.owners.map((o) => (
                            <tr key={o.taxpayer_id} className="bg-slate-50">
                              <td className="px-5 py-1.5 font-medium">
                                {o.name}: after tax
                              </td>
                              <td className="px-5 py-1.5 text-right font-medium tabular-nums">
                                {money(o.after_tax)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                      {x.flags.length > 0 && (
                        <ul className="list-disc space-y-1 px-9 py-3 text-xs text-slate-600">
                          {x.flags.map((f) => (
                            <li key={f}>{f}</li>
                          ))}
                        </ul>
                      )}
                    </Card>
                  ))}
                </div>
              </>
            )}
          </>
        )}
      </main>
    </>
  );
}
