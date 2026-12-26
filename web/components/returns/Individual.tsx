"use client";

import {
  Cloud,
  CloudOff,
  Download,
  FileUp,
  Paperclip,
  Plus,
  Trash2,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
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
import { del, download, get, patch, post, upload } from "@/lib/api";
import { dateTime, friendly, money } from "@/lib/format";
import type {
  Binder,
  CchReport,
  DocItem,
  IndividualWorkpaper,
  SharePointCopy,
} from "@/lib/returns";
import { Flags, Num, SectionCard, td, tdr, th, thr } from "./shared";

type Tab = "documents" | "precalc" | "binder" | "cch";

const STATUS = {
  requested: { label: "Requested", tone: "warn" },
  received: { label: "Received", tone: "info" },
  reviewed: { label: "Reviewed", tone: "good" },
  na: { label: "Not applicable", tone: "neutral" },
} as const;

export default function IndividualWorkpapers({
  path,
  wp,
  reload,
}: {
  path: string;
  wp: IndividualWorkpaper;
  reload: () => Promise<void>;
}) {
  const [tab, setTab] = useState<Tab>("documents");
  const onChange = () => void reload();
  return (
    <div className="space-y-4">
      <Flags flags={wp.flags} />
      <Tabs<Tab>
        value={tab}
        onChange={setTab}
        items={[
          {
            value: "documents",
            label: `Documents (${wp.progress.received} of ${wp.progress.total})`,
          },
          { value: "precalc", label: "Pre-calculation" },
          { value: "binder", label: "Prep binder" },
          { value: "cch", label: "CCH import" },
        ]}
      />
      {tab === "documents" && (
        <Documents path={path} wp={wp} onChange={onChange} />
      )}
      {tab === "precalc" && <PreCalc path={path} wp={wp} onChange={onChange} />}
      {tab === "binder" && (
        <BinderTab path={path} wp={wp} onChange={onChange} />
      )}
      {tab === "cch" && <CchTab path={path} wp={wp} onChange={onChange} />}
    </div>
  );
}

type P = { path: string; wp: IndividualWorkpaper; onChange: () => void };

function Documents({ path, wp, onChange }: P) {
  const [open, setOpen] = useState<DocItem | null>(null);
  const [adding, setAdding] = useState(false);
  const [tpl, setTpl] = useState("custom");
  const [name, setName] = useState("");
  const [payer, setPayer] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const [target, setTarget] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function addItem() {
    setBusy(true);
    try {
      await post(`${path}/items`, { item_key: tpl, name, payer });
      setAdding(false);
      setName("");
      setPayer("");
      onChange();
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy(false);
    }
  }
  async function setStatus(it: DocItem, status: DocItem["status"]) {
    try {
      await patch(`${path}/items/${it.id}`, { status });
      onChange();
    } catch (e) {
      toast.error(friendly(e));
    }
  }
  async function remove(it: DocItem) {
    try {
      await del(`${path}/items/${it.id}`);
      onChange();
    } catch (e) {
      toast.error(friendly(e));
    }
  }
  async function onFiles(files: FileList | null) {
    if (!files) return;
    for (const f of Array.from(files)) {
      try {
        const q = target ? `?item_id=${target}` : "";
        await upload(`${path}/documents${q}`, f);
        toast.success(`Attached ${f.name}`);
      } catch (e) {
        toast.error(`${f.name}: ${friendly(e)}`);
      }
    }
    if (fileRef.current) fileRef.current.value = "";
    onChange();
  }
  async function copyAll() {
    try {
      const r = await post<{ queued: number }>(`${path}/sharepoint-sync`);
      toast.success(
        r.queued
          ? `Copying ${r.queued} files to SharePoint`
          : "Everything is already in SharePoint",
      );
      onChange();
    } catch (e) {
      toast.error(friendly(e));
    }
  }
  function pick(itemId: string | null) {
    setTarget(itemId);
    fileRef.current?.click();
  }
  const groups = wp.items.reduce<Record<string, DocItem[]>>((acc, it) => {
    (acc[it.category] ||= []).push(it);
    return acc;
  }, {});

  return (
    <SectionCard
      path={path}
      ret={wp.return}
      sectionKey="documents"
      onChange={onChange}
      title="Document list"
      description="Customize the list for this client, attach each document to its item and key the amounts the pre-calculation uses. Files stay in Gameplan for the binder."
      actions={
        <>
          <Button
            variant="ghost"
            icon={<Cloud className="h-4 w-4" />}
            onClick={copyAll}
          >
            Copy to SharePoint
          </Button>
          <Button
            variant="secondary"
            icon={<FileUp className="h-4 w-4" />}
            onClick={() => pick(null)}
          >
            Upload unfiled
          </Button>
          <Button
            icon={<Plus className="h-4 w-4" />}
            onClick={() => setAdding(true)}
          >
            Add item
          </Button>
        </>
      }
    >
      <input
        ref={fileRef}
        type="file"
        multiple
        accept=".pdf,.png,.jpg,.jpeg,.gif,.webp,.xlsx,.csv,.txt"
        className="hidden"
        onChange={(e) => onFiles(e.target.files)}
      />
      {wp.items.length === 0 && (
        <EmptyState
          title="No items"
          description="Add the documents you expect for this return."
        />
      )}
      {Object.entries(groups).map(([cat, items]) => (
        <div key={cat}>
          <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
            {cat}
          </h3>
          <table className="w-full text-sm">
            <tbody className="divide-y divide-slate-100">
              {items.map((it) => (
                <tr
                  key={it.id}
                  className={it.status === "na" ? "opacity-60" : ""}
                >
                  <td className={td}>
                    <button
                      className="text-left font-medium text-brand-700 hover:underline"
                      onClick={() => setOpen(it)}
                    >
                      {it.name}
                    </button>
                    {it.payer && (
                      <span className="ml-2 text-slate-500">{it.payer}</span>
                    )}
                    {it.linked_entity_id && (
                      <Badge tone="brand">From Gameplan return</Badge>
                    )}
                  </td>
                  <td className={td}>
                    {it.documents.map((d) => (
                      <button
                        key={d.id}
                        className="mr-2 inline-flex items-center gap-1 text-xs text-slate-600 hover:text-slate-900"
                        onClick={() =>
                          download(`${path}/documents/${d.id}`, d.name).catch(
                            (e) => toast.error(friendly(e)),
                          )
                        }
                      >
                        <Paperclip className="h-3 w-3" />
                        {d.name}
                        <SpMark sp={d.sharepoint} />
                      </button>
                    ))}
                  </td>
                  <td className={td + " w-40"}>
                    <Select
                      aria-label={`Status of ${it.name}`}
                      className="h-8"
                      value={it.status}
                      onChange={(e) =>
                        setStatus(it, e.target.value as DocItem["status"])
                      }
                    >
                      {Object.entries(STATUS).map(([k, v]) => (
                        <option key={k} value={k}>
                          {v.label}
                        </option>
                      ))}
                    </Select>
                  </td>
                  <td className={td + " w-28 whitespace-nowrap text-right"}>
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label={`Attach to ${it.name}`}
                      onClick={() => pick(it.id)}
                    >
                      <FileUp className="h-4 w-4" />
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label={`Delete ${it.name}`}
                      onClick={() => remove(it)}
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      {wp.unfiled_documents.length > 0 && (
        <Alert tone="info" title="Unfiled documents">
          {wp.unfiled_documents.map((d) => d.name).join(", ")}. Open an item to
          file them.
        </Alert>
      )}
      <ItemModal
        item={open}
        setItem={setOpen}
        path={path}
        wp={wp}
        onChange={onChange}
      />
      <Modal
        open={adding}
        onOpenChange={setAdding}
        title="Add document item"
        footer={
          <>
            <Button variant="secondary" onClick={() => setAdding(false)}>
              Cancel
            </Button>
            <Button
              onClick={addItem}
              loading={busy}
              disabled={tpl === "custom" && !name}
            >
              Add
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <Field label="Type" htmlFor="it-t">
            <Select
              id="it-t"
              value={tpl}
              onChange={(e) => setTpl(e.target.value)}
            >
              <option value="custom">Custom item</option>
              {wp.templates.map((t) => (
                <option key={t.key} value={t.key}>
                  {t.category}: {t.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Name" htmlFor="it-n" hint="Blank uses the type's name.">
            <Input
              id="it-n"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </Field>
          <Field label="Payer or issuer" htmlFor="it-p">
            <Input
              id="it-p"
              value={payer}
              onChange={(e) => setPayer(e.target.value)}
            />
          </Field>
        </div>
      </Modal>
    </SectionCard>
  );
}

function ItemModal({
  item,
  setItem,
  path,
  wp,
  onChange,
}: P & { item: DocItem | null; setItem: (i: DocItem | null) => void }) {
  const [data, setData] = useState<Record<string, string>>({});
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setData(item?.data ?? {});
    setNote(item?.note ?? "");
  }, [item]);
  if (!item) return null;
  async function save() {
    if (!item) return;
    setBusy(true);
    try {
      await patch(`${path}/items/${item.id}`, { data, note });
      setItem(null);
      onChange();
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy(false);
    }
  }
  async function file(docId: string) {
    if (!item) return;
    try {
      await patch(`${path}/documents/${docId}`, { item_id: item.id });
      onChange();
      toast.success("Filed");
    } catch (e) {
      toast.error(friendly(e));
    }
  }
  return (
    <Modal
      open
      onOpenChange={(o) => !o && setItem(null)}
      title={item.name + (item.payer ? ` | ${item.payer}` : "")}
      description={
        item.in_precalc
          ? "Amounts keyed here feed the pre-calculation."
          : "Kept for the binder; not used in the pre-calculation."
      }
      footer={
        <>
          <Button variant="secondary" onClick={() => setItem(null)}>
            Cancel
          </Button>
          <Button onClick={save} loading={busy}>
            Save
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        {item.item_key === "k1" && (
          <Field label="Form of the K-1" htmlFor="k1-form">
            <Select
              id="k1-form"
              value={data.form ?? ""}
              onChange={(e) => setData({ ...data, form: e.target.value })}
            >
              <option value="">
                {item.linked_entity_id ? "From the Gameplan return" : "Choose"}
              </option>
              <option value="1120-S">1120-S</option>
              <option value="1065">1065</option>
            </Select>
          </Field>
        )}
        {item.linked_entity_id && (
          <p className="text-xs text-slate-500">
            Leave amounts blank to use the K-1 from this company&apos;s Gameplan
            return. Amounts entered here replace it.
          </p>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          {item.fields.map((f) => (
            <Field key={f.key} label={f.label} htmlFor={`f-${f.key}`}>
              <Input
                id={`f-${f.key}`}
                className={f.kind === "text" ? "" : "text-right"}
                value={data[f.key] ?? ""}
                onChange={(e) => setData({ ...data, [f.key]: e.target.value })}
              />
            </Field>
          ))}
        </div>
        <Field label="Note" htmlFor="it-note">
          <Input
            id="it-note"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </Field>
        {wp.unfiled_documents.length > 0 && (
          <div className="text-sm">
            <p className="mb-1 font-medium">File an unfiled document here</p>
            {wp.unfiled_documents.map((d) => (
              <Button
                key={d.id}
                size="sm"
                variant="secondary"
                className="mr-1"
                onClick={() => file(d.id)}
              >
                {d.name}
              </Button>
            ))}
          </div>
        )}
      </div>
    </Modal>
  );
}

const PRECALC: [string, string][] = [
  ["Wages", "wages"],
  ["Interest", "interest"],
  ["Ordinary dividends", "ordinary_dividends"],
  ["Capital gain included", "capital_gain"],
  ["K-1 business income", "k1_income"],
  ["Total income", "total_income"],
  ["Adjusted gross income", "agi"],
  ["Deduction (standard or itemized)", "deduction"],
  ["Qualified business income deduction", "qbi_deduction"],
  ["Taxable income", "taxable_income"],
  ["Income tax", "income_tax"],
  ["Alternative minimum tax", "amt"],
  ["Self-employment tax", "se_tax"],
  ["Net investment income tax", "niit"],
  ["Additional Medicare tax", "additional_medicare"],
  ["Total federal tax", "total_federal_tax"],
  ["Federal withholding", "federal_withholding"],
  ["Federal estimates paid", "federal_estimates_paid"],
  ["Federal balance due (refund)", "federal_balance_due"],
  ["State tax", "state_tax"],
];

function PreCalc({ path, wp, onChange }: P) {
  const l = wp.precalc?.lines;
  return (
    <SectionCard
      path={path}
      ret={wp.return}
      sectionKey="precalc"
      onChange={onChange}
      title="Pre-calculation"
      description="Computed from the amounts keyed on the document list and K-1s from Gameplan business returns. Compare to the tax software after data entry."
    >
      {!l ? (
        <EmptyState
          title="Not computed"
          description="Key amounts on the document list."
        />
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-4">
            <Stat label="AGI" value={money(l.agi)} />
            <Stat label="Taxable income" value={money(l.taxable_income)} />
            <Stat
              label="Total federal tax"
              value={money(l.total_federal_tax)}
              emphasis
            />
            <Stat
              label="Balance due (refund)"
              value={money(l.federal_balance_due)}
            />
          </div>
          <div className="grid gap-6 lg:grid-cols-2">
            <table className="w-full text-sm">
              <tbody className="divide-y divide-slate-100">
                {PRECALC.map(([label, key]) => (
                  <tr
                    key={key}
                    className={
                      key.startsWith("total") || key === "agi"
                        ? "font-semibold"
                        : ""
                    }
                  >
                    <td className={td}>{label}</td>
                    <td className={tdr}>
                      <Num v={l[key]} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="space-y-4">
              {wp.k1s.length > 0 && (
                <div>
                  <h3 className="mb-1 text-sm font-semibold">K-1s</h3>
                  <table className="w-full text-sm">
                    <thead className="bg-slate-50">
                      <tr>
                        <th className={th}>Entity</th>
                        <th className={thr}>Ordinary</th>
                        <th className={thr}>GP</th>
                        <th className={thr}>Portfolio</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {wp.k1s.map((k) => (
                        <tr key={k.item_id}>
                          <td className={td}>
                            {k.name}
                            <div className="text-xs text-slate-400">
                              {k.source}
                            </div>
                          </td>
                          <td className={tdr}>
                            <Num v={k.ordinary_income} />
                          </td>
                          <td className={tdr}>
                            <Num v={k.guaranteed_payments} />
                          </td>
                          <td className={tdr}>
                            <Num
                              v={String(
                                Number(k.interest) +
                                  Number(k.dividends) +
                                  Number(k.capital_gain),
                              )}
                            />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <div>
                <h3 className="mb-1 text-sm font-semibold">Inputs used</h3>
                <table className="w-full text-sm">
                  <tbody className="divide-y divide-slate-100">
                    {Object.entries(wp.inputs).map(([k, v]) => (
                      <tr key={k}>
                        <td className={td + " text-slate-600"}>
                          {k.replace(/_/g, " ")}
                        </td>
                        <td className={tdr}>
                          <Num v={v} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {wp.outstanding.length > 0 && (
                <Alert tone="warn" title="Still outstanding">
                  {wp.outstanding.join(", ")}
                </Alert>
              )}
              {wp.no_amounts.length > 0 && (
                <Alert tone="warn" title="Received with no amounts keyed">
                  {wp.no_amounts.join(", ")}
                </Alert>
              )}
            </div>
          </div>
        </>
      )}
    </SectionCard>
  );
}

function BinderTab({ path, wp, onChange }: P) {
  const [rows, setRows] = useState<Binder[] | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => {
    get<Binder[]>(`${path}/binders`)
      .then(setRows)
      .catch((e: unknown) => toast.error(friendly(e)));
  }, [path]);
  useEffect(load, [load]);
  useEffect(() => {
    if (!rows?.some((b) => b.status === "queued")) return;
    const t = setTimeout(load, 3000);
    return () => clearTimeout(t);
  }, [rows, load]);
  async function build() {
    setBusy(true);
    try {
      await post(`${path}/binders`);
      load();
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <SectionCard
      path={path}
      ret={wp.return}
      sectionKey="binder"
      onChange={onChange}
      title="Prep binder"
      description="One PDF: cover, index with page numbers, the pre-calculation, then every PDF and image in document-list order. Spreadsheets and text files are listed but not merged."
      actions={
        <Button onClick={build} loading={busy}>
          Build binder
        </Button>
      }
    >
      {!rows ? null : rows.length === 0 ? (
        <EmptyState
          title="No binder yet"
          description="Build one when the documents are in."
        />
      ) : (
        <table className="w-full text-sm">
          <thead className="bg-slate-50">
            <tr>
              <th className={th}>Version</th>
              <th className={th}>Built</th>
              <th className={th}>By</th>
              <th className={th}>Status</th>
              <th className={thr}>Pages</th>
              <th className={th} />
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((b) => (
              <tr key={b.id}>
                <td className={td}>v{b.version}</td>
                <td className={td}>{dateTime(b.created_at)}</td>
                <td className={td}>{b.created_by}</td>
                <td className={td}>
                  <Badge
                    tone={
                      b.status === "ready"
                        ? "good"
                        : b.status === "failed"
                          ? "bad"
                          : "info"
                    }
                  >
                    {b.status}
                  </Badge>
                  {b.error && (
                    <div className="text-xs text-rose-600">{b.error}</div>
                  )}
                </td>
                <td className={tdr}>{b.pages || ""}</td>
                <td className={td}>
                  {b.sharepoint.url ? (
                    <a
                      href={b.sharepoint.url}
                      target="_blank"
                      rel="noreferrer"
                      className="text-xs text-brand-700 hover:underline"
                    >
                      Open in SharePoint
                    </a>
                  ) : (
                    <SpMark sp={b.sharepoint} />
                  )}
                </td>
                <td className={td}>
                  {b.status === "ready" && (
                    <Button
                      size="sm"
                      variant="secondary"
                      icon={<Download className="h-4 w-4" />}
                      onClick={() =>
                        download(
                          `${path}/binders/${b.id}/pdf`,
                          "Prep Binder.pdf",
                        ).catch((e) => toast.error(friendly(e)))
                      }
                    >
                      Download
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </SectionCard>
  );
}

function SpMark({ sp }: { sp: SharePointCopy }) {
  if (!sp || !sp.status) return null;
  if (sp.status === "synced")
    return (
      <span title="Copied to SharePoint">
        <Cloud
          className="h-3 w-3 text-emerald-600"
          aria-label="In SharePoint"
        />
      </span>
    );
  if (sp.status === "failed")
    return (
      <span title={sp.error}>
        <CloudOff
          className="h-3 w-3 text-rose-600"
          aria-label={`SharePoint copy failed: ${sp.error}`}
        />
      </span>
    );
  return (
    <span title="Copying to SharePoint">
      <Cloud
        className="h-3 w-3 text-slate-400"
        aria-label="Copying to SharePoint"
      />
    </span>
  );
}

function CchTab({ path, wp, onChange }: P) {
  const [rep, setRep] = useState<CchReport | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const load = useCallback(() => {
    get<CchReport>(`${path}/cch`)
      .then(setRep)
      .catch((e: unknown) => toast.error(friendly(e)));
  }, [path]);
  useEffect(load, [load, wp]);
  async function onFile(files: FileList | null) {
    const f = files?.[0];
    if (!f) return;
    try {
      setRep(await upload<CchReport>(`${path}/prior-year-dat`, f, "PUT"));
      toast.success("Prior-year export loaded");
    } catch (e) {
      toast.error(friendly(e));
    }
    if (fileRef.current) fileRef.current.value = "";
  }
  async function removePrior() {
    try {
      await del(`${path}/prior-year-dat`);
      load();
    } catch (e) {
      toast.error(friendly(e));
    }
  }
  const tone = { MISSING: "bad", CHANGED: "warn", NEW: "good" } as const;
  return (
    <SectionCard
      path={path}
      ret={wp.return}
      sectionKey="cch"
      onChange={onChange}
      title="CCH Axcess import file"
      description="Builds a .dat file (UTF-16, CRLF) from the amounts keyed on the document list. The header comes from last year's CCH export so it matches the client in CCH. Import in CCH, then tie the return to the pre-calculation."
      actions={
        <>
          <Button
            variant="secondary"
            icon={<FileUp className="h-4 w-4" />}
            onClick={() => fileRef.current?.click()}
          >
            {rep?.prior_year
              ? "Replace prior-year export"
              : "Upload prior-year export"}
          </Button>
          <Button
            icon={<Download className="h-4 w-4" />}
            disabled={!rep?.ready}
            onClick={() =>
              download(`${path}/cch.dat`, "CCH Import.dat").catch((e) =>
                toast.error(friendly(e)),
              )
            }
          >
            Download .dat
          </Button>
        </>
      }
    >
      <input
        ref={fileRef}
        type="file"
        accept=".dat"
        className="hidden"
        onChange={(e) => onFile(e.target.files)}
      />
      {!rep ? null : (
        <>
          {rep.prior_year ? (
            <p className="text-sm text-slate-600">
              Prior year: {rep.prior_year.name} ({rep.prior_year.year}, client
              ID {rep.prior_year.client_id || "blank"}).{" "}
              <button
                className="text-brand-700 hover:underline"
                onClick={removePrior}
              >
                Remove
              </button>
            </p>
          ) : (
            <p className="text-sm text-slate-600">
              Export last year&apos;s return from CCH (Return Manager &gt;
              Utilities &gt; Tax Data &gt; Export) and upload it here.
            </p>
          )}
          <Flags flags={rep.flags} />
          {rep.alerts.length > 0 && (
            <div>
              <h3 className="mb-1 text-sm font-semibold">
                Prior-year comparison
              </h3>
              <table className="w-full text-sm">
                <tbody className="divide-y divide-slate-100">
                  {rep.alerts.map((a, i) => (
                    <tr key={i}>
                      <td className={td + " w-28"}>
                        <Badge tone={tone[a.level]}>{a.level}</Badge>
                      </td>
                      <td className={td}>{a.form}</td>
                      <td className={td}>{a.detail}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div>
            <h3 className="mb-1 text-sm font-semibold">In the import file</h3>
            {rep.lines.length === 0 ? (
              <p className="text-sm text-slate-500">Nothing yet.</p>
            ) : (
              <table className="w-full text-sm">
                <thead className="bg-slate-50">
                  <tr>
                    <th className={th}>Document</th>
                    <th className={th}>Box or field</th>
                    <th className={th}>CCH form</th>
                    <th className={th}>Field</th>
                    <th className={thr}>Value</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {rep.lines.map((l, i) => (
                    <tr key={i}>
                      <td className={td}>
                        {l.document}
                        {l.payer && (
                          <span className="ml-1 text-slate-500">{l.payer}</span>
                        )}
                      </td>
                      <td className={td}>{l.field}</td>
                      <td className={td}>
                        {l.form} #{l.instance}
                      </td>
                      <td className={td + " tabular-nums"}>{l.cch_field}</td>
                      <td className={tdr + " tabular-nums"}>{l.value}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
          {rep.not_mapped.length > 0 && (
            <div>
              <h3 className="mb-1 text-sm font-semibold">Key by hand in CCH</h3>
              <table className="w-full text-sm">
                <tbody className="divide-y divide-slate-100">
                  {rep.not_mapped.map((n, i) => (
                    <tr key={i}>
                      <td className={td}>
                        {n.document}
                        {n.payer && (
                          <span className="ml-1 text-slate-500">{n.payer}</span>
                        )}
                      </td>
                      <td className={td}>{n.field}</td>
                      <td className={tdr}>
                        <Num v={n.value} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="text-xs text-slate-500">
            {rep.map_rows} CCH field mappings loaded. Each mapping cites its
            source and stays marked unverified until confirmed with Field Tag in
            CCH.
          </p>
        </>
      )}
    </SectionCard>
  );
}
