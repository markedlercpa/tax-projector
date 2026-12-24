"use client";

import { Plus, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import {
  Alert,
  Badge,
  Button,
  EmptyState,
  Field,
  Input,
  Modal,
  Select,
  Stat,
  Tabs,
} from "@/components/ui";
import { del, get, patch, post } from "@/lib/api";
import { friendly, money } from "@/lib/format";
import type {
  Apportionment,
  BookTaxRow,
  BusinessWorkpaper,
  FactorSet,
} from "@/lib/returns";
import { Flags, Num, SectionCard, td, tdr, th, thr } from "./shared";

type Tab = "tb" | "book_tax" | "assets" | "states" | "basis" | "return";
type Category = { code: string; name: string; pl_section: string };

export default function BusinessWorkpapers({
  path,
  wp,
  reload,
}: {
  path: string;
  wp: BusinessWorkpaper;
  reload: () => Promise<void>;
}) {
  const [tab, setTab] = useState<Tab>("tb");
  const onChange = () => void reload();
  return (
    <div className="space-y-4">
      <Flags flags={wp.flags} />
      <Tabs<Tab>
        value={tab}
        onChange={setTab}
        items={[
          { value: "tb", label: "Trial balance" },
          { value: "book_tax", label: "Book to tax (M-1, M-3)" },
          { value: "assets", label: "Fixed assets" },
          { value: "states", label: "State apportionment" },
          { value: "basis", label: "Basis and M-2" },
          { value: "return", label: "Return preview" },
        ]}
      />
      {tab === "tb" && <TrialBalance path={path} wp={wp} onChange={onChange} />}
      {tab === "book_tax" && (
        <BookToTax path={path} wp={wp} onChange={onChange} />
      )}
      {tab === "assets" && <Assets path={path} wp={wp} onChange={onChange} />}
      {tab === "states" && <States path={path} wp={wp} onChange={onChange} />}
      {tab === "basis" && <Basis path={path} wp={wp} onChange={onChange} />}
      {tab === "return" && <Preview path={path} wp={wp} onChange={onChange} />}
    </div>
  );
}

type P = { path: string; wp: BusinessWorkpaper; onChange: () => void };

function TrialBalance({ path, wp, onChange }: P) {
  const tb = wp.trial_balance;
  const [cats, setCats] = useState<Category[]>([]);
  const [ajeOpen, setAjeOpen] = useState(false);
  useEffect(() => {
    get<Category[]>("/tax-categories")
      .then(setCats)
      .catch(() => undefined);
  }, []);
  async function map(accountId: string, code: string) {
    try {
      await patch(`${path}/accounts/${accountId}`, {
        tax_category_code: code || null,
      });
      onChange();
    } catch (e) {
      toast.error(friendly(e));
    }
  }
  async function removeAje(id: string) {
    try {
      await del(`${path}/ajes/${id}`);
      onChange();
    } catch (e) {
      toast.error(friendly(e));
    }
  }
  const bs = tb.balance_sheet;
  return (
    <SectionCard
      path={path}
      ret={wp.return}
      sectionKey="tb"
      onChange={onChange}
      title={`Adjusted trial balance at ${tb.period_end}`}
      description="Year-end balances from the Accounting and finance module, plus book adjusting entries. Map each income and expense account to its tax line."
      actions={
        <Button
          icon={<Plus className="h-4 w-4" />}
          variant="secondary"
          onClick={() => setAjeOpen(true)}
          disabled={!tb.loaded}
        >
          Adjusting entry
        </Button>
      }
    >
      {!tb.loaded ? (
        <EmptyState
          title="No trial balance for this year end"
          description={`Load the ${tb.period_end} balances on the Accounting and finance tab (QuickBooks pull or import), then come back.`}
        />
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-4">
            <Stat
              label="Book income (loss)"
              value={money(tb.book_income)}
              emphasis
            />
            <Stat label="Out of balance" value={money(tb.out_of_balance)} />
            <Stat label="Total assets" value={money(bs.total_assets)} />
            <Stat
              label="Balance sheet difference"
              value={money(bs.difference)}
              hint="Assets less liabilities, equity and current-year income"
            />
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50">
                <tr>
                  <th className={th}>Account</th>
                  <th className={th}>Type</th>
                  <th className={th}>Tax line</th>
                  <th className={thr}>Unadjusted</th>
                  <th className={thr}>AJEs</th>
                  <th className={thr}>Adjusted</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {tb.rows.map((r) => (
                  <tr key={r.account_id}>
                    <td className={td}>{r.name}</td>
                    <td className={td + " text-slate-500"}>{r.acct_type}</td>
                    <td className={td}>
                      <Select
                        aria-label={`Tax line for ${r.name}`}
                        value={r.category ?? ""}
                        onChange={(e) => map(r.account_id, e.target.value)}
                        className={
                          "h-8 w-64 " +
                          (r.is_pl && !r.category && Number(r.adjusted) !== 0
                            ? "border-amber-400"
                            : "")
                        }
                      >
                        <option value="">
                          {r.suggested_category
                            ? `Not mapped (suggested ${r.suggested_category})`
                            : "Not mapped"}
                        </option>
                        {cats.map((c) => (
                          <option key={c.code} value={c.code}>
                            {c.name}
                          </option>
                        ))}
                      </Select>
                    </td>
                    <td className={tdr}>
                      <Num v={r.unadjusted} />
                    </td>
                    <td className={tdr}>
                      {Number(r.aje) ? <Num v={r.aje} /> : ""}
                    </td>
                    <td className={tdr + " font-medium"}>
                      <Num v={r.adjusted} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {wp.ajes.length > 0 && (
            <div>
              <h3 className="mb-1 text-sm font-semibold">
                Book adjusting entries
              </h3>
              <table className="w-full text-sm">
                <tbody className="divide-y divide-slate-100">
                  {wp.ajes.map((j) =>
                    j.lines.map((l, i) => (
                      <tr key={`${j.id}-${i}`}>
                        <td className={td + " w-16"}>
                          {i === 0 ? `AJE ${j.number}` : ""}
                        </td>
                        <td className={td}>{i === 0 ? j.description : ""}</td>
                        <td className={td}>{l.account}</td>
                        <td className={tdr}>
                          <Num v={l.amount} />
                        </td>
                        <td className={td + " w-10"}>
                          {i === 0 && (
                            <Button
                              size="sm"
                              variant="ghost"
                              aria-label={`Delete AJE ${j.number}`}
                              onClick={() => removeAje(j.id)}
                            >
                              <Trash2 className="h-4 w-4" />
                            </Button>
                          )}
                        </td>
                      </tr>
                    )),
                  )}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
      <AjeModal
        open={ajeOpen}
        setOpen={setAjeOpen}
        path={path}
        wp={wp}
        onChange={onChange}
      />
    </SectionCard>
  );
}

function AjeModal({
  open,
  setOpen,
  path,
  wp,
  onChange,
}: P & { open: boolean; setOpen: (o: boolean) => void }) {
  const [desc, setDesc] = useState("");
  const [lines, setLines] = useState([
    { account_id: "", amount: "" },
    { account_id: "", amount: "" },
  ]);
  const [busy, setBusy] = useState(false);
  const total =
    lines.reduce((s, l) => s + Math.round(Number(l.amount || 0) * 100), 0) /
    100;
  async function save() {
    setBusy(true);
    try {
      await post(`${path}/ajes`, { description: desc, lines });
      setOpen(false);
      setDesc("");
      setLines([
        { account_id: "", amount: "" },
        { account_id: "", amount: "" },
      ]);
      onChange();
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      open={open}
      onOpenChange={setOpen}
      title="Book adjusting entry"
      description="Debits positive, credits negative. The entry must balance."
      footer={
        <>
          <span className="mr-auto text-sm tabular-nums text-slate-500">
            Difference {money(total)}
          </span>
          <Button variant="secondary" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button onClick={save} loading={busy} disabled={!desc || total !== 0}>
            Save entry
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <Field label="Description" htmlFor="aje-desc">
          <Input
            id="aje-desc"
            value={desc}
            onChange={(e) => setDesc(e.target.value)}
          />
        </Field>
        {lines.map((l, i) => (
          <div key={i} className="flex gap-2">
            <Select
              aria-label={`Account ${i + 1}`}
              value={l.account_id}
              onChange={(e) =>
                setLines(
                  lines.map((x, j) =>
                    j === i ? { ...x, account_id: e.target.value } : x,
                  ),
                )
              }
            >
              <option value="">Account</option>
              {wp.trial_balance.rows.map((r) => (
                <option key={r.account_id} value={r.account_id}>
                  {r.name}
                </option>
              ))}
            </Select>
            <Input
              aria-label={`Amount ${i + 1}`}
              className="w-36 text-right"
              value={l.amount}
              placeholder="0.00"
              onChange={(e) =>
                setLines(
                  lines.map((x, j) =>
                    j === i ? { ...x, amount: e.target.value } : x,
                  ),
                )
              }
            />
          </div>
        ))}
        <Button
          size="sm"
          variant="ghost"
          onClick={() => setLines([...lines, { account_id: "", amount: "" }])}
        >
          Add line
        </Button>
      </div>
    </Modal>
  );
}

const EMPTY_ROW = {
  description: "",
  kind: "permanent" as "permanent" | "temporary",
  m1_line: "",
  m3_line: "",
  amount: "",
  beginning_cumulative: "0",
  authority: "",
  note: "",
};

function BookToTax({ path, wp, onChange }: P) {
  const [edit, setEdit] = useState<BookTaxRow | "new" | null>(null);
  const [form, setForm] = useState(EMPTY_ROW);
  const [busy, setBusy] = useState(false);
  const m1 = wp.m1;
  function openRow(r: BookTaxRow | "new") {
    setEdit(r);
    setForm(
      r === "new"
        ? { ...EMPTY_ROW, m1_line: wp.catalog.m1[0]?.line ?? "" }
        : {
            description: r.description,
            kind: r.kind,
            m1_line: r.m1_line,
            m3_line: r.m3_line,
            amount: r.amount,
            beginning_cumulative: r.beginning_cumulative,
            authority: r.authority,
            note: r.note,
          },
    );
  }
  async function save() {
    setBusy(true);
    try {
      if (edit === "new") await post(`${path}/book-tax`, form);
      else if (edit) await patch(`${path}/book-tax/${edit.id}`, form);
      setEdit(null);
      onChange();
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy(false);
    }
  }
  async function remove(id: string) {
    try {
      await del(`${path}/book-tax/${id}`);
      onChange();
    } catch (e) {
      toast.error(friendly(e));
    }
  }
  const lineLabel = (l: string) =>
    wp.catalog.m1.find((x) => x.line === l)?.label ?? "";
  return (
    <div className="space-y-4">
      <SectionCard
        path={path}
        ret={wp.return}
        sectionKey="book_tax"
        onChange={onChange}
        title="Schedule M-1: book income to income per return"
        description="Meals, depreciation and disposals come from the trial balance and fixed asset ledger. Add every other difference below with its authority."
        actions={
          <Button
            icon={<Plus className="h-4 w-4" />}
            variant="secondary"
            onClick={() => openRow("new")}
          >
            Book-tax difference
          </Button>
        }
      >
        <table className="w-full text-sm">
          <thead className="bg-slate-50">
            <tr>
              <th className={th}>Line</th>
              <th className={th}>Description</th>
              <th className={th}>Kind</th>
              <th className={thr}>Amount</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            <tr className="font-medium">
              <td className={td}>1</td>
              <td className={td}>Net income (loss) per books</td>
              <td className={td} />
              <td className={tdr}>
                <Num v={m1.book_income} />
              </td>
            </tr>
            {m1.lines.map((ln) =>
              ln.items.map((it) => (
                <tr key={`${ln.line}-${it.key}`}>
                  <td className={td}>{ln.line}</td>
                  <td className={td}>
                    {it.label}
                    <span className="ml-2 text-xs text-slate-400">
                      {lineLabel(ln.line)}
                    </span>
                  </td>
                  <td className={td}>
                    <Badge tone={it.kind === "temporary" ? "info" : "neutral"}>
                      {it.kind}
                    </Badge>
                    {it.source === "computed" && (
                      <span className="ml-1 text-xs text-slate-400">
                        computed
                      </span>
                    )}
                  </td>
                  <td className={tdr}>
                    <Num v={ln.side === "add" ? it.amount : `-${it.amount}`} />
                  </td>
                </tr>
              )),
            )}
            <tr className="border-t-2 border-slate-300 font-semibold">
              <td className={td} />
              <td className={td}>Income per return</td>
              <td className={td} />
              <td className={tdr}>
                <Num v={m1.income_per_return} />
              </td>
            </tr>
            {m1.expected !== null && (
              <tr
                className={
                  Number(m1.difference) ? "bg-amber-50" : "text-slate-500"
                }
              >
                <td className={td} />
                <td className={td}>{m1.expected_label} (computed return)</td>
                <td className={td}>
                  Difference <Num v={m1.difference} />
                </td>
                <td className={tdr}>
                  <Num v={m1.expected} />
                </td>
              </tr>
            )}
          </tbody>
        </table>
        <Flags flags={m1.flags} />
        {wp.book_tax_rows.length > 0 && (
          <div>
            <h3 className="mb-1 text-sm font-semibold">Entered differences</h3>
            <table className="w-full text-sm">
              <thead className="bg-slate-50">
                <tr>
                  <th className={th}>Description</th>
                  <th className={th}>M-1</th>
                  <th className={th}>M-3</th>
                  <th className={th}>Authority</th>
                  <th className={thr}>Amount</th>
                  <th className={th} />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {wp.book_tax_rows.map((r) => (
                  <tr key={r.id}>
                    <td className={td}>
                      <button
                        className="text-left text-brand-700 hover:underline"
                        onClick={() => openRow(r)}
                      >
                        {r.description}
                      </button>
                    </td>
                    <td className={td}>{r.m1_line}</td>
                    <td className={td}>
                      {r.m3_line || (
                        <span className="text-amber-600">None</span>
                      )}
                    </td>
                    <td className={td + " max-w-xs truncate text-slate-500"}>
                      {r.authority}
                    </td>
                    <td className={tdr}>
                      <Num v={r.amount} />
                    </td>
                    <td className={td}>
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label={`Delete ${r.description}`}
                        onClick={() => remove(r.id)}
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </SectionCard>

      <SectionCard
        path={path}
        ret={wp.return}
        sectionKey="m3"
        onChange={onChange}
        title="Schedule M-3 and temporary differences"
        description={
          wp.m3.required
            ? `Schedule M-3 required: ${wp.m3.reason}`
            : "Schedule M-3 not required by the total assets test on the trial balance. The temporary and permanent split is kept for the provision and next year."
        }
      >
        <table className="w-full text-sm">
          <thead className="bg-slate-50">
            <tr>
              <th className={th}>Line</th>
              <th className={th}>Description</th>
              <th className={thr}>Temporary</th>
              <th className={thr}>Permanent</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {wp.m3.rows.map((r) => (
              <tr key={r.line}>
                <td className={td}>{r.line}</td>
                <td className={td}>{r.label}</td>
                <td className={tdr}>
                  <Num v={r.temporary} />
                </td>
                <td className={tdr}>
                  <Num v={r.permanent} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {wp.m3.unclassified.length > 0 && (
          <Alert tone="warn">
            No M-3 line yet: {wp.m3.unclassified.join(", ")}
          </Alert>
        )}
        <h3 className="text-sm font-semibold">
          Temporary difference roll-forward
        </h3>
        <table className="w-full text-sm">
          <thead className="bg-slate-50">
            <tr>
              <th className={th}>Difference</th>
              <th className={thr}>Beginning</th>
              <th className={thr}>Current year</th>
              <th className={thr}>Ending</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {wp.temporary.map((t) => (
              <tr key={t.key}>
                <td className={td}>{t.description}</td>
                <td className={tdr}>
                  <Num v={t.beginning} />
                </td>
                <td className={tdr}>
                  <Num v={t.current} />
                </td>
                <td className={tdr}>
                  <Num v={t.ending} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </SectionCard>

      <Modal
        open={edit !== null}
        onOpenChange={(o) => !o && setEdit(null)}
        title={edit === "new" ? "Book-tax difference" : "Edit difference"}
        description="Amount is the effect on taxable income: positive adds, negative subtracts."
        footer={
          <>
            <Button variant="secondary" onClick={() => setEdit(null)}>
              Cancel
            </Button>
            <Button
              onClick={save}
              loading={busy}
              disabled={!form.description || !form.amount || !form.authority}
            >
              Save
            </Button>
          </>
        }
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="sm:col-span-2">
            <Field label="Description" htmlFor="bt-d">
              <Input
                id="bt-d"
                value={form.description}
                onChange={(e) =>
                  setForm({ ...form, description: e.target.value })
                }
              />
            </Field>
          </div>
          <Field label="Kind" htmlFor="bt-k">
            <Select
              id="bt-k"
              value={form.kind}
              onChange={(e) =>
                setForm({
                  ...form,
                  kind: e.target.value as "permanent" | "temporary",
                })
              }
            >
              <option value="permanent">Permanent</option>
              <option value="temporary">Temporary</option>
            </Select>
          </Field>
          <Field label="Amount" htmlFor="bt-a">
            <Input
              id="bt-a"
              value={form.amount}
              onChange={(e) => setForm({ ...form, amount: e.target.value })}
            />
          </Field>
          <Field label="Schedule M-1 line" htmlFor="bt-m1">
            <Select
              id="bt-m1"
              value={form.m1_line}
              onChange={(e) => setForm({ ...form, m1_line: e.target.value })}
            >
              {wp.catalog.m1.map((l) => (
                <option key={l.line} value={l.line}>
                  {l.line}: {l.label}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Schedule M-3 line" htmlFor="bt-m3">
            <Select
              id="bt-m3"
              value={form.m3_line}
              onChange={(e) => setForm({ ...form, m3_line: e.target.value })}
            >
              <option value="">None</option>
              {wp.catalog.m3.map((l) => (
                <option key={l.line} value={l.line}>
                  {l.line}: {l.label}
                </option>
              ))}
            </Select>
          </Field>
          {form.kind === "temporary" && (
            <Field label="Cumulative at beginning of year" htmlFor="bt-b">
              <Input
                id="bt-b"
                value={form.beginning_cumulative}
                onChange={(e) =>
                  setForm({ ...form, beginning_cumulative: e.target.value })
                }
              />
            </Field>
          )}
          <div className="sm:col-span-2">
            <Field
              label="Authority"
              htmlFor="bt-au"
              hint="Code section, regulation or ruling, and the facts it depends on."
            >
              <Input
                id="bt-au"
                value={form.authority}
                onChange={(e) =>
                  setForm({ ...form, authority: e.target.value })
                }
              />
            </Field>
          </div>
          <div className="sm:col-span-2">
            <Field label="Note" htmlFor="bt-n">
              <Input
                id="bt-n"
                value={form.note}
                onChange={(e) => setForm({ ...form, note: e.target.value })}
              />
            </Field>
          </div>
        </div>
      </Modal>
    </div>
  );
}

function Assets({ path, wp, onChange }: P) {
  const a = wp.assets;
  const t = a.totals;
  return (
    <SectionCard
      path={path}
      ret={wp.return}
      sectionKey="assets"
      onChange={onChange}
      title="Fixed asset ledger"
      description="Tax figures from the company's fixed asset register; book figures by each asset's book method. Add or change assets on the plan's Fixed assets tab."
    >
      {!a.has_assets ? (
        <EmptyState
          title="No fixed assets in service"
          description="Add assets to the company's register to build the ledger."
        />
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-4">
            <Stat
              label="Tax depreciation"
              value={money(t.tax_current)}
              emphasis
            />
            <Stat
              label="Book depreciation (ledger)"
              value={money(t.book_current)}
            />
            <Stat
              label="Depreciation on trial balance"
              value={money(t.tb_depreciation)}
            />
            <Stat
              label="Ledger less trial balance"
              value={money(t.tb_variance)}
            />
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50">
                <tr>
                  <th className={th}>Asset</th>
                  <th className={th}>In service</th>
                  <th className={thr}>Cost</th>
                  <th className={thr}>Tax accum. beg.</th>
                  <th className={thr}>Sec. 179</th>
                  <th className={thr}>Bonus</th>
                  <th className={thr}>MACRS</th>
                  <th className={thr}>Tax accum. end</th>
                  <th className={th}>Book</th>
                  <th className={thr}>Book current</th>
                  <th className={thr}>Book accum. end</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {a.rows.map((r) => (
                  <tr key={r.asset_id}>
                    <td className={td}>
                      {r.description}
                      {r.disposed && <Badge tone="warn">Disposed</Badge>}
                    </td>
                    <td className={td + " tabular-nums"}>
                      {r.placed_in_service}
                    </td>
                    <td className={tdr}>
                      <Num v={r.cost} />
                    </td>
                    <td className={tdr}>
                      <Num v={r.tax_begin} />
                    </td>
                    <td className={tdr}>
                      <Num v={r.sec179} />
                    </td>
                    <td className={tdr}>
                      <Num v={r.bonus} />
                    </td>
                    <td className={tdr}>
                      <Num v={r.macrs} />
                    </td>
                    <td className={tdr}>
                      <Num v={r.tax_end} />
                    </td>
                    <td className={td}>
                      {{
                        tax: "Same as tax",
                        sl: "Straight-line",
                        none: "None",
                      }[r.book_method] ?? r.book_method}
                    </td>
                    <td className={tdr}>
                      <Num v={r.book_current} />
                    </td>
                    <td className={tdr}>
                      <Num v={r.book_end} />
                    </td>
                  </tr>
                ))}
                <tr className="border-t-2 border-slate-300 font-semibold">
                  <td className={td}>Total</td>
                  <td className={td} />
                  <td className={tdr}>
                    <Num v={t.cost} />
                  </td>
                  <td className={tdr}>
                    <Num v={t.tax_begin} />
                  </td>
                  <td className={td} colSpan={2} />
                  <td className={tdr}>
                    <Num v={t.tax_current} />
                  </td>
                  <td className={tdr}>
                    <Num v={t.tax_end} />
                  </td>
                  <td className={td} />
                  <td className={tdr}>
                    <Num v={t.book_current} />
                  </td>
                  <td className={tdr}>
                    <Num v={t.book_end} />
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <Flags flags={a.flags} />
        </>
      )}
    </SectionCard>
  );
}

const FACTORS: { key: keyof FactorSet; label: string }[] = [
  { key: "sales", label: "Sales" },
  { key: "payroll", label: "Payroll" },
  { key: "property_begin", label: "Property, beginning" },
  { key: "property_end", label: "Property, end" },
];

function States({ path, wp, onChange }: P) {
  const ap = wp.apportionment;
  const initial: Apportionment = useMemo(
    () => ({
      everywhere: { ...ap.everywhere },
      states: ap.states.map((s) => ({ state: s.state, ...s.inputs })),
    }),
    [ap],
  );
  const [draft, setDraft] = useState<Apportionment>(initial);
  const [newState, setNewState] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => setDraft(initial), [initial]);
  async function save(next = draft) {
    setBusy(true);
    try {
      await patch(path, { apportionment: next });
      onChange();
      toast.success("Saved");
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy(false);
    }
  }
  const results = Object.fromEntries(ap.states.map((s) => [s.state, s]));
  return (
    <SectionCard
      path={path}
      ret={wp.return}
      sectionKey="states"
      onChange={onChange}
      title="State apportionment"
      description="Enter the everywhere amounts once and each state's amounts. Formulas and weights come from the rate table for each state."
      actions={
        <>
          <Button
            variant="secondary"
            onClick={() =>
              setDraft({ ...draft, everywhere: { ...ap.suggestions } })
            }
          >
            Fill everywhere from books
          </Button>
          <Button onClick={() => save()} loading={busy}>
            Save
          </Button>
        </>
      }
    >
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-slate-50">
            <tr>
              <th className={th}>State</th>
              {FACTORS.map((f) => (
                <th key={f.key} className={thr}>
                  {f.label}
                </th>
              ))}
              <th className={thr}>Apportionment</th>
              <th className={thr}>Apportioned income</th>
              <th className={th} />
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            <tr className="bg-slate-50/60 font-medium">
              <td className={td}>Everywhere</td>
              {FACTORS.map((f) => (
                <td key={f.key} className={td}>
                  <Input
                    aria-label={`Everywhere ${f.label}`}
                    className="h-8 text-right"
                    value={draft.everywhere[f.key] ?? ""}
                    placeholder={money(ap.suggestions[f.key])}
                    onChange={(e) =>
                      setDraft({
                        ...draft,
                        everywhere: {
                          ...draft.everywhere,
                          [f.key]: e.target.value,
                        },
                      })
                    }
                  />
                </td>
              ))}
              <td className={tdr}>100%</td>
              <td className={tdr}>
                <Num v={ap.base_income} />
              </td>
              <td className={td} />
            </tr>
            {draft.states.map((s, i) => {
              const r = results[s.state];
              return (
                <tr key={s.state}>
                  <td className={td + " font-medium"}>{s.state}</td>
                  {FACTORS.map((f) => (
                    <td key={f.key} className={td}>
                      <Input
                        aria-label={`${s.state} ${f.label}`}
                        className="h-8 text-right"
                        value={s[f.key] ?? ""}
                        onChange={(e) =>
                          setDraft({
                            ...draft,
                            states: draft.states.map((x, j) =>
                              j === i ? { ...x, [f.key]: e.target.value } : x,
                            ),
                          })
                        }
                      />
                    </td>
                  ))}
                  <td className={tdr}>
                    {r?.result?.pct
                      ? `${(Number(r.result.pct) * 100).toFixed(4)}%`
                      : ""}
                  </td>
                  <td className={tdr}>
                    <Num v={r?.apportioned_income ?? ""} />
                  </td>
                  <td className={td}>
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label={`Remove ${s.state}`}
                      onClick={() =>
                        setDraft({
                          ...draft,
                          states: draft.states.filter((_, j) => j !== i),
                        })
                      }
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="flex items-end gap-2">
        <Field label="Add state" htmlFor="ap-new">
          <Input
            id="ap-new"
            className="w-24 uppercase"
            maxLength={2}
            value={newState}
            onChange={(e) => setNewState(e.target.value.toUpperCase())}
          />
        </Field>
        <Button
          variant="secondary"
          disabled={
            newState.length !== 2 ||
            draft.states.some((s) => s.state === newState)
          }
          onClick={() => {
            setDraft({
              ...draft,
              states: [...draft.states, { state: newState }],
            });
            setNewState("");
          }}
        >
          Add
        </Button>
      </div>
      {ap.states.map(
        (s) =>
          s.result && (
            <p key={s.state} className="text-xs text-slate-500">
              {s.state}: weights{" "}
              {Object.entries(s.result.weights)
                .map(([k, v]) => `${k} ${v}`)
                .join(", ")}
              . {s.result.authority}
            </p>
          ),
      )}
      <Flags flags={ap.states.flatMap((s) => s.flags)} />
    </SectionCard>
  );
}

const OWNER_FIELDS: { key: string; label: string; forms?: string[] }[] = [
  { key: "beginning_basis", label: "Beginning stock or capital basis" },
  {
    key: "beginning_debt_basis",
    label: "Beginning debt basis",
    forms: ["1120-S"],
  },
  { key: "capital_contributions", label: "Contributions" },
  { key: "distributions", label: "Distributions (blank: books by percent)" },
  {
    key: "shareholder_loans_made",
    label: "Loans to the company",
    forms: ["1120-S"],
  },
  {
    key: "shareholder_loan_repayments",
    label: "Loan repayments",
    forms: ["1120-S"],
  },
  {
    key: "liabilities_share_change",
    label: "Change in share of liabilities",
    forms: ["1065"],
  },
  { key: "prior_suspended_loss", label: "Prior suspended losses" },
];

function Basis({ path, wp, onChange }: P) {
  const form = wp.return.return_form;
  const [owners, setOwners] = useState<Record<string, Record<string, string>>>(
    wp.return.settings.owners ?? {},
  );
  const [m2b, setM2b] = useState(wp.return.settings.m2?.beginning ?? "");
  const [busy, setBusy] = useState(false);
  async function save() {
    setBusy(true);
    try {
      await patch(path, { owners, m2_beginning: m2b || "0" });
      onChange();
      toast.success("Saved");
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy(false);
    }
  }
  const fields = OWNER_FIELDS.filter((f) => !f.forms || f.forms.includes(form));
  return (
    <SectionCard
      path={path}
      ret={wp.return}
      sectionKey="basis"
      onChange={onChange}
      title={form === "1120" ? "Schedule M-2" : "Owner basis and Schedule M-2"}
      description="Basis is computed only for owners with a beginning basis entered. Next year's return carries each ending balance forward."
      actions={
        <Button onClick={save} loading={busy}>
          Save
        </Button>
      }
    >
      {form !== "1120" && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50">
              <tr>
                <th className={th}>Owner</th>
                {fields.map((f) => (
                  <th key={f.key} className={thr}>
                    {f.label}
                  </th>
                ))}
                <th className={thr}>K-1 ordinary</th>
                <th className={thr}>Ending basis</th>
                <th className={thr}>Suspended loss</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {wp.basis.owners.map((o) => (
                <tr key={o.owner_id}>
                  <td className={td}>
                    {o.owner_name}
                    <span className="ml-1 text-xs text-slate-400">
                      {Number(o.profit_pct)}%
                    </span>
                  </td>
                  {fields.map((f) => (
                    <td key={f.key} className={td}>
                      <Input
                        aria-label={`${o.owner_name} ${f.label}`}
                        className="h-8 w-28 text-right"
                        value={owners[o.owner_id]?.[f.key] ?? ""}
                        onChange={(e) =>
                          setOwners({
                            ...owners,
                            [o.owner_id]: {
                              ...(owners[o.owner_id] ?? {}),
                              [f.key]: e.target.value,
                            },
                          })
                        }
                      />
                    </td>
                  ))}
                  <td className={tdr}>
                    <Num v={o.k1?.ordinary_income} />
                  </td>
                  <td className={tdr + " font-medium"}>
                    {o.result ? (
                      <Num v={String(o.result.ending_stock)} />
                    ) : (
                      <span className="text-xs text-slate-400">
                        Enter beginning basis
                      </span>
                    )}
                  </td>
                  <td className={tdr}>
                    {o.result ? (
                      <Num v={String(o.result.loss_suspended)} />
                    ) : (
                      ""
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <h3 className="mb-1 text-sm font-semibold">{wp.m2.title}</h3>
          <table className="w-full text-sm">
            <tbody className="divide-y divide-slate-100">
              {wp.m2.rows.map((r, i) => (
                <tr
                  key={r.label}
                  className={i === wp.m2.rows.length - 1 ? "font-semibold" : ""}
                >
                  <td className={td}>{r.label}</td>
                  <td className={tdr}>
                    <Num v={r.amount} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-1 text-xs text-slate-500">
            {wp.m2.authority}. {wp.m2.note}
          </p>
        </div>
        <Field label="Schedule M-2 balance at beginning of year" htmlFor="m2b">
          <Input
            id="m2b"
            value={m2b}
            onChange={(e) => setM2b(e.target.value)}
            className="w-40 text-right"
          />
        </Field>
      </div>
    </SectionCard>
  );
}

function Preview({ path, wp, onChange }: P) {
  const pv = wp.preview as Record<
    string,
    string | Record<string, string>
  > | null;
  return (
    <SectionCard
      path={path}
      ret={wp.return}
      sectionKey="return"
      onChange={onChange}
      title="Return preview"
      description="The same engine as planning, run on the adjusted trial balance and the fixed asset ledger. Use it to tie out the return in the tax software."
    >
      {!pv ? (
        <EmptyState
          title="Not computed"
          description="Load the trial balance and map the income and expense accounts."
        />
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-4">
            <Stat
              label="Book income"
              value={money(String(pv.book_income ?? ""))}
            />
            <Stat
              label="Ordinary business income"
              value={money(String(pv.ordinary_business_income ?? ""))}
              emphasis
            />
            <Stat
              label="Federal tax at entity"
              value={money(String(pv.federal_tax ?? "0"))}
            />
            <Stat
              label="Income per M-1"
              value={money(wp.m1.income_per_return)}
            />
          </div>
          {typeof pv.separately_stated === "object" && pv.separately_stated && (
            <table className="w-full text-sm">
              <tbody className="divide-y divide-slate-100">
                {Object.entries(
                  pv.separately_stated as Record<string, string>,
                ).map(([k, v]) => (
                  <tr key={k}>
                    <td className={td}>{k.replace(/_/g, " ")}</td>
                    <td className={tdr}>
                      <Num v={v} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </SectionCard>
  );
}
