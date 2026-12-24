"use client";

import { FileUp, Pencil, Plus, Trash2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import ConfirmDialog, { type ConfirmRequest } from "@/components/ConfirmDialog";
import { usePlan } from "@/components/plan/PlanContext";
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
} from "@/components/ui";
import { ApiError, api, get, patch, post } from "@/lib/api";
import { dateOnly, friendly, money, usd } from "@/lib/format";
import type { AssetClass, FixedAsset, FixedAssetSchedules } from "@/lib/types";

type Draft = {
  description: string;
  class_key: string;
  cost: string;
  placed_in_service: string;
  sec179: string;
  bonus_pct: string;
  bonus_elect_out: boolean;
  disposed_on: string;
  sale_price: string;
  note: string;
  book_method: "tax" | "sl" | "none";
  book_life_months: string;
};

const clean = (v: string) => v.replace(/[$,\s]/g, "");

function emptyDraft(year: number, cls: string): Draft {
  return {
    description: "",
    class_key: cls,
    cost: "",
    placed_in_service: `${year}-01-01`,
    sec179: "0",
    bonus_pct: "",
    bonus_elect_out: false,
    disposed_on: "",
    sale_price: "0",
    note: "",
    book_method: "tax",
    book_life_months: "",
  };
}

function toDraft(a: FixedAsset): Draft {
  return {
    description: a.description,
    class_key: a.class_key,
    cost: a.cost,
    placed_in_service: a.placed_in_service,
    sec179: a.sec179,
    bonus_pct: a.bonus_pct ?? "",
    bonus_elect_out: a.bonus_elect_out,
    disposed_on: a.disposed_on ?? "",
    sale_price: a.sale_price,
    note: a.note,
    book_method: a.book_method ?? "tax",
    book_life_months: a.book_life_months ? String(a.book_life_months) : "",
  };
}

export default function FixedAssetsPage() {
  const { base, planBase, plan, canEdit } = usePlan();
  const [data, setData] = useState<FixedAssetSchedules | null>(null);
  const [classes, setClasses] = useState<AssetClass[]>([]);
  const [entityId, setEntityId] = useState("");
  const [view, setView] = useState<"register" | "schedule">("register");
  const [error, setError] = useState("");
  const [editing, setEditing] = useState<{
    id: string | null;
    draft: Draft;
  } | null>(null);
  const [importing, setImporting] = useState(false);
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null);

  const load = useCallback(async () => {
    try {
      const [d, c] = await Promise.all([
        get<FixedAssetSchedules>(`${planBase}/fixed-assets?years=5`),
        get<AssetClass[]>(`${base}/asset-classes`),
      ]);
      setData(d);
      setClasses(c);
      setEntityId((cur) => cur || d.entities[0]?.entity_id || "");
      setError("");
    } catch (e) {
      setError(friendly(e));
    }
  }, [base, planBase]);

  useEffect(() => {
    void load();
  }, [load]);

  const ent = data?.entities.find((e) => e.entity_id === entityId);
  const classLabel = useMemo(
    () => Object.fromEntries(classes.map((c) => [c.key, c.label])),
    [classes],
  );
  const unverified = classes.some((c) => !c.verified);

  return (
    <>
      <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Fixed assets</h1>
          <p className="mt-0.5 text-sm text-slate-500">
            Tax asset register by entity, with MACRS, bonus and Section 179.
            When an entity has assets, this register replaces book depreciation
            in the calculation.
          </p>
        </div>
        {ent && canEdit && (
          <div className="flex gap-2">
            <Button
              variant="secondary"
              icon={<FileUp className="h-4 w-4" />}
              onClick={() => setImporting(true)}
            >
              Import CSV
            </Button>
            <Button
              icon={<Plus className="h-4 w-4" />}
              onClick={() =>
                setEditing({
                  id: null,
                  draft: emptyDraft(plan.tax_year, classes[0]?.key ?? ""),
                })
              }
            >
              Add asset
            </Button>
          </div>
        )}
      </div>
      {error && <Alert tone="bad">{error}</Alert>}
      {!data && !error && <Spinner />}
      {data && data.entities.length === 0 && (
        <EmptyState
          title="No entities yet"
          description="Add entities on the setup step, then record their assets here."
        />
      )}
      {data && ent && (
        <div className="space-y-5">
          {unverified && (
            <Alert tone="warn" title="Asset classes unverified">
              Recovery periods and methods come from the seed table and are
              marked unverified until a reviewer checks them against Rev. Proc.
              87-56 and Pub. 946.
            </Alert>
          )}
          <div className="flex flex-wrap items-end gap-4">
            <Field label="Entity" htmlFor="fa-ent">
              <Select
                id="fa-ent"
                value={entityId}
                onChange={(e) => setEntityId(e.target.value)}
              >
                {data.entities.map((e) => (
                  <option key={e.entity_id} value={e.entity_id}>
                    {e.name} ({e.return_form}){" "}
                    {e.assets.length ? `· ${e.assets.length} assets` : ""}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <Tabs
            value={view}
            onChange={setView}
            items={[
              { value: "register", label: "Register" },
              { value: "schedule", label: "5-year schedule" },
            ]}
          />
          {view === "register" ? (
            <Register
              assets={ent.assets}
              classLabel={classLabel}
              canEdit={canEdit}
              onEdit={(a) => setEditing({ id: a.id, draft: toDraft(a) })}
              onDelete={(a) =>
                setConfirm({
                  title: "Delete asset",
                  body: (
                    <>
                      Delete <strong>{a.description}</strong> ({usd(a.cost)})
                      from the register? Every plan for this client uses the
                      register.
                    </>
                  ),
                  confirmLabel: "Delete asset",
                  run: async () => {
                    await api<void>("DELETE", `${base}/assets/${a.id}`);
                    toast.success("Asset deleted");
                    await load();
                  },
                })
              }
            />
          ) : (
            <Schedule data={data} entityId={entityId} />
          )}
          {data.notes.length > 0 && (
            <Card title="Rate assumptions">
              <ul className="list-disc space-y-1 pl-5 text-sm text-slate-600">
                {data.notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            </Card>
          )}
        </div>
      )}
      {editing && ent && (
        <AssetModal
          key={editing.id ?? "new"}
          base={base}
          entityId={ent.entity_id}
          classes={classes}
          id={editing.id}
          initial={editing.draft}
          onClose={() => setEditing(null)}
          onSaved={async () => {
            setEditing(null);
            await load();
          }}
        />
      )}
      {importing && ent && (
        <ImportModal
          base={base}
          entityId={ent.entity_id}
          entityName={ent.name}
          onClose={() => setImporting(false)}
          onDone={async () => {
            setImporting(false);
            await load();
          }}
        />
      )}
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
    </>
  );
}

function Register({
  assets,
  classLabel,
  canEdit,
  onEdit,
  onDelete,
}: {
  assets: FixedAsset[];
  classLabel: Record<string, string>;
  canEdit: boolean;
  onEdit: (a: FixedAsset) => void;
  onDelete: (a: FixedAsset) => void;
}) {
  if (assets.length === 0)
    return (
      <EmptyState
        title="No assets for this entity"
        description="Add assets one at a time or import a depreciation schedule as CSV. Until then the calculation uses the depreciation inputs."
      />
    );
  const total = assets.reduce((s, a) => s + Number(a.cost), 0);
  return (
    <Card padded={false}>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <th className="px-4 py-2">Description</th>
              <th className="px-4 py-2">Class</th>
              <th className="px-4 py-2">In service</th>
              <th className="px-4 py-2 text-right">Cost</th>
              <th className="px-4 py-2 text-right">Sec. 179</th>
              <th className="px-4 py-2">Bonus</th>
              <th className="px-4 py-2">Disposed</th>
              {canEdit && <th className="px-4 py-2" />}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {assets.map((a) => (
              <tr key={a.id}>
                <td className="px-4 py-2 font-medium text-slate-900">
                  {a.description}
                </td>
                <td className="px-4 py-2 text-slate-600">
                  {classLabel[a.class_key] ?? a.class_key}
                </td>
                <td className="px-4 py-2">{dateOnly(a.placed_in_service)}</td>
                <td className="px-4 py-2 text-right tabular-nums">
                  {money(a.cost)}
                </td>
                <td className="px-4 py-2 text-right tabular-nums">
                  {money(a.sec179)}
                </td>
                <td className="px-4 py-2">
                  {a.bonus_elect_out ? (
                    <Badge>Elected out</Badge>
                  ) : a.bonus_pct !== null ? (
                    `${a.bonus_pct}%`
                  ) : (
                    "Rate table"
                  )}
                </td>
                <td className="px-4 py-2">
                  {a.disposed_on
                    ? `${dateOnly(a.disposed_on)} for ${usd(a.sale_price)}`
                    : ""}
                </td>
                {canEdit && (
                  <td className="whitespace-nowrap px-4 py-2 text-right">
                    <Button
                      variant="ghost"
                      size="sm"
                      aria-label={`Edit ${a.description}`}
                      onClick={() => onEdit(a)}
                    >
                      <Pencil className="h-4 w-4" />
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      aria-label={`Delete ${a.description}`}
                      onClick={() => onDelete(a)}
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
          <tfoot className="border-t border-slate-200 font-medium">
            <tr>
              <td className="px-4 py-2" colSpan={3}>
                Total ({assets.length})
              </td>
              <td className="px-4 py-2 text-right tabular-nums">
                {money(total)}
              </td>
              <td colSpan={canEdit ? 4 : 3} />
            </tr>
          </tfoot>
        </table>
      </div>
    </Card>
  );
}

function Schedule({
  data,
  entityId,
}: {
  data: FixedAssetSchedules;
  entityId: string;
}) {
  const ent = data.entities.find((e) => e.entity_id === entityId);
  const [year, setYear] = useState(String(data.years[0]));
  if (!ent || ent.assets.length === 0)
    return (
      <Alert tone="info">
        No assets for this entity, so there is no tax depreciation schedule.
      </Alert>
    );
  const yrs = data.years.map(String);
  const cur = ent.years[year];
  const flags = Array.from(
    new Set(yrs.flatMap((y) => ent.years[y]?.flags ?? [])),
  );
  return (
    <div className="space-y-5">
      <Card title="Tax depreciation by year" padded={false}>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-4 py-2" />
                {yrs.map((y) => (
                  <th key={y} className="px-4 py-2 text-right">
                    {y}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(
                [
                  ["Section 179", "sec179"],
                  ["Bonus", "bonus"],
                  ["MACRS and amortization", "regular"],
                  ["Total deduction", "total"],
                  ["Ordinary gain (recapture)", "ordinary_gain"],
                  ["Section 1231 gain", "sec1231_gain"],
                  ["Unrecaptured 1250 gain", "unrecaptured_1250"],
                ] as const
              ).map(([label, k]) => (
                <tr key={k} className={k === "total" ? "font-medium" : ""}>
                  <td className="px-4 py-2">{label}</td>
                  {yrs.map((y) => (
                    <td key={y} className="px-4 py-2 text-right tabular-nums">
                      {money(ent.years[y]?.[k])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <Card
        title="By asset"
        actions={
          <Select
            aria-label="Year"
            value={year}
            onChange={(e) => setYear(e.target.value)}
          >
            {yrs.map((y) => (
              <option key={y}>{y}</option>
            ))}
          </Select>
        }
        padded={false}
      >
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-4 py-2">Asset</th>
                <th className="px-4 py-2">Conv.</th>
                <th className="px-4 py-2 text-right">Beginning basis</th>
                <th className="px-4 py-2 text-right">179</th>
                <th className="px-4 py-2 text-right">Bonus</th>
                <th className="px-4 py-2 text-right">Depreciation</th>
                <th className="px-4 py-2 text-right">Accumulated</th>
                <th className="px-4 py-2 text-right">Ending basis</th>
                <th className="px-4 py-2 text-right">Gain</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {cur?.rows.map((r) => (
                <tr key={r.asset_id}>
                  <td className="px-4 py-2">
                    {r.description}
                    {r.disposed && (
                      <span className="ml-2">
                        <Badge tone="warn">Disposed</Badge>
                      </span>
                    )}
                  </td>
                  <td className="px-4 py-2">{r.convention}</td>
                  <td className="px-4 py-2 text-right tabular-nums">
                    {money(r.beginning_basis)}
                  </td>
                  <td className="px-4 py-2 text-right tabular-nums">
                    {money(r.sec179)}
                  </td>
                  <td className="px-4 py-2 text-right tabular-nums">
                    {money(r.bonus)}
                  </td>
                  <td className="px-4 py-2 text-right tabular-nums">
                    {money(r.depreciation)}
                  </td>
                  <td className="px-4 py-2 text-right tabular-nums">
                    {money(r.accumulated)}
                  </td>
                  <td className="px-4 py-2 text-right tabular-nums">
                    {money(r.ending_basis)}
                  </td>
                  <td className="px-4 py-2 text-right tabular-nums">
                    {r.disposed ? money(r.gain) : ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      {flags.length > 0 && (
        <Alert tone="warn" title="Review points">
          <ul className="list-disc space-y-1 pl-5">
            {flags.map((f) => (
              <li key={f}>{f}</li>
            ))}
          </ul>
        </Alert>
      )}
    </div>
  );
}

function AssetModal({
  base,
  entityId,
  classes,
  id,
  initial,
  onClose,
  onSaved,
}: {
  base: string;
  entityId: string;
  classes: AssetClass[];
  id: string | null;
  initial: Draft;
  onClose: () => void;
  onSaved: () => Promise<void>;
}) {
  const [d, setD] = useState<Draft>(initial);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const cls = classes.find((c) => c.key === d.class_key);
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) =>
    setD((x) => ({ ...x, [k]: v }));

  async function save() {
    setBusy(true);
    setErr("");
    const body: Record<string, unknown> = {
      description: d.description,
      class_key: d.class_key,
      cost: clean(d.cost),
      placed_in_service: d.placed_in_service,
      sec179: clean(d.sec179) || "0",
      bonus_elect_out: d.bonus_elect_out,
      note: d.note,
      book_method: d.book_method,
      book_life_months:
        d.book_method === "sl" && d.book_life_months
          ? Number(d.book_life_months)
          : null,
    };
    if (id) {
      if (d.bonus_pct === "") body.clear_bonus_pct = true;
      else body.bonus_pct = d.bonus_pct;
      if (d.disposed_on === "") body.clear_disposal = true;
      else {
        body.disposed_on = d.disposed_on;
        body.sale_price = clean(d.sale_price) || "0";
      }
    } else {
      if (d.bonus_pct !== "") body.bonus_pct = d.bonus_pct;
      if (d.disposed_on !== "") {
        body.disposed_on = d.disposed_on;
        body.sale_price = clean(d.sale_price) || "0";
      }
    }
    try {
      if (id) await patch(`${base}/assets/${id}`, body);
      else await post(`${base}/entities/${entityId}/assets`, body);
      toast.success(id ? "Asset updated" : "Asset added");
      await onSaved();
    } catch (e) {
      setErr(friendly(e));
      setBusy(false);
    }
  }

  return (
    <Modal
      open
      onOpenChange={(o) => !o && onClose()}
      title={id ? "Edit asset" : "Add asset"}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            loading={busy}
            onClick={() => void save()}
            disabled={!d.description.trim() || !clean(d.cost)}
          >
            Save
          </Button>
        </>
      }
    >
      <div className="grid gap-4 sm:grid-cols-2">
        {err && (
          <div className="sm:col-span-2">
            <Alert tone="bad">{err}</Alert>
          </div>
        )}
        <div className="sm:col-span-2">
          <Field label="Description" htmlFor="a-desc">
            <Input
              id="a-desc"
              value={d.description}
              onChange={(e) => set("description", e.target.value)}
            />
          </Field>
        </div>
        <div className="sm:col-span-2">
          <Field
            label="Asset class"
            htmlFor="a-cls"
            hint={
              cls
                ? `${cls.method} ${cls.convention} · ${cls.authority}`
                : undefined
            }
          >
            <Select
              id="a-cls"
              value={d.class_key}
              onChange={(e) => set("class_key", e.target.value)}
            >
              {classes.map((c) => (
                <option key={c.key} value={c.key}>
                  {c.label}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <Field label="Cost" htmlFor="a-cost">
          <Input
            id="a-cost"
            inputMode="decimal"
            value={d.cost}
            onChange={(e) => set("cost", e.target.value)}
          />
        </Field>
        <Field label="Placed in service" htmlFor="a-pis">
          <Input
            id="a-pis"
            type="date"
            value={d.placed_in_service}
            onChange={(e) => set("placed_in_service", e.target.value)}
          />
        </Field>
        <Field
          label="Section 179 expense"
          htmlFor="a-179"
          hint={
            cls && !cls.sec179_eligible
              ? "Not eligible for this class"
              : "Limited by the yearly cap and phase-out"
          }
        >
          <Input
            id="a-179"
            inputMode="decimal"
            value={d.sec179}
            disabled={!!cls && !cls.sec179_eligible}
            onChange={(e) => set("sec179", e.target.value)}
          />
        </Field>
        <Field
          label="Bonus %"
          htmlFor="a-bonus"
          hint="Blank uses the rate table for the year placed in service"
        >
          <Input
            id="a-bonus"
            inputMode="decimal"
            value={d.bonus_pct}
            disabled={d.bonus_elect_out || (!!cls && !cls.bonus_eligible)}
            onChange={(e) => set("bonus_pct", e.target.value)}
          />
        </Field>
        <label className="flex items-center gap-2 text-sm sm:col-span-2">
          <input
            type="checkbox"
            checked={d.bonus_elect_out}
            onChange={(e) => set("bonus_elect_out", e.target.checked)}
          />
          Elect out of bonus depreciation for this asset (Sec. 168(k)(7))
        </label>
        <Field
          label="Disposed on"
          htmlFor="a-disp"
          hint="Leave blank if still in service"
        >
          <Input
            id="a-disp"
            type="date"
            value={d.disposed_on}
            onChange={(e) => set("disposed_on", e.target.value)}
          />
        </Field>
        <Field label="Sale price" htmlFor="a-sale">
          <Input
            id="a-sale"
            inputMode="decimal"
            value={d.sale_price}
            disabled={!d.disposed_on}
            onChange={(e) => set("sale_price", e.target.value)}
          />
        </Field>
        <Field
          label="Book depreciation"
          htmlFor="a-book"
          hint="For the compliance fixed asset ledger and Schedule M-1."
        >
          <Select
            id="a-book"
            value={d.book_method}
            onChange={(e) =>
              set("book_method", e.target.value as Draft["book_method"])
            }
          >
            <option value="tax">Same as tax</option>
            <option value="sl">Straight-line</option>
            <option value="none">None (not depreciated on the books)</option>
          </Select>
        </Field>
        <Field label="Book life in months" htmlFor="a-life">
          <Input
            id="a-life"
            inputMode="numeric"
            value={d.book_life_months}
            disabled={d.book_method !== "sl"}
            onChange={(e) => set("book_life_months", e.target.value)}
          />
        </Field>
        <div className="sm:col-span-2">
          <Field label="Note" htmlFor="a-note">
            <Input
              id="a-note"
              value={d.note}
              onChange={(e) => set("note", e.target.value)}
            />
          </Field>
        </div>
      </div>
    </Modal>
  );
}

function ImportModal({
  base,
  entityId,
  entityName,
  onClose,
  onDone,
}: {
  base: string;
  entityId: string;
  entityName: string;
  onClose: () => void;
  onDone: () => Promise<void>;
}) {
  const [csv, setCsv] = useState("");
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<string[]>([]);

  async function readFile(f: File) {
    if (f.size > 2_000_000) {
      setErrors(["The file is over 2 MB. Split it and import in parts."]);
      return;
    }
    setCsv(await f.text());
  }

  async function run() {
    setBusy(true);
    setErrors([]);
    try {
      const r = await post<{ imported: number }>(
        `${base}/entities/${entityId}/assets/import`,
        { csv },
      );
      toast.success(`Imported ${r.imported} assets`);
      await onDone();
    } catch (e) {
      setErrors(
        e instanceof ApiError ? [e.message, ...e.details] : [friendly(e)],
      );
      setBusy(false);
    }
  }

  return (
    <Modal
      open
      onOpenChange={(o) => !o && onClose()}
      title={`Import assets for ${entityName}`}
      description="All rows or none: if any row has a problem, nothing is imported and every problem is listed."
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            loading={busy}
            disabled={!csv.trim()}
            onClick={() => void run()}
          >
            Import
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-sm text-slate-600">
          Required columns:{" "}
          <strong>description, class, cost, placed in service</strong>.
          Optional: section 179, bonus %, disposed, sale price. Class can be a
          class name or a recovery period (3, 5, 7, 10, 15, 20, 27.5, 39). Dates
          as YYYY-MM-DD or MM/DD/YYYY.
        </p>
        <Input
          type="file"
          accept=".csv,text/csv"
          onChange={(e) =>
            e.target.files?.[0] && void readFile(e.target.files[0])
          }
        />
        <textarea
          aria-label="CSV text"
          className="h-48 w-full rounded-md border border-slate-300 p-2 font-mono text-xs"
          placeholder={
            "description,class,cost,placed in service\nDelivery truck,5,48000,2026-03-15"
          }
          value={csv}
          onChange={(e) => setCsv(e.target.value)}
        />
        {errors.length > 0 && (
          <Alert tone="bad">
            <ul className="list-disc space-y-1 pl-5">
              {errors.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          </Alert>
        )}
      </div>
    </Modal>
  );
}
