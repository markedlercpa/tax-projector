"use client";

import { Building2, Check, Plus, Trash2, Users } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import ClientHeader from "@/components/client/ClientHeader";
import { useDeal } from "@/components/deal/useDeal";
import {
  Alert,
  Badge,
  Button,
  Card,
  Field,
  Input,
  Modal,
  Select,
  Spinner,
  cx,
} from "@/components/ui";
import { del, get, patch, post, put } from "@/lib/api";
import { RETURN_FORMS, friendly } from "@/lib/format";
import { SIDE_LABEL } from "@/lib/records";
import type { Deal, HomeData } from "@/lib/types";

const DATE_FIELDS: { key: string; label: string }[] = [
  { key: "engaged", label: "Engaged" },
  { key: "loi_signed", label: "LOI signed" },
  { key: "exclusivity_ends", label: "Exclusivity ends" },
  { key: "target_close", label: "Target close" },
  { key: "closed", label: "Closed" },
];

export default function DealOverview() {
  const { tenantId } = useParams<{ tenantId: string }>();
  const { base, deal, setDeal, ws, error, canEdit, canManage } =
    useDeal(tenantId);
  const [home, setHome] = useState<HomeData | null>(null);
  const [dates, setDates] = useState<Record<string, string>>({});
  const [desc, setDesc] = useState("");
  const [partyOpen, setPartyOpen] = useState(false);
  const [partyId, setPartyId] = useState("");
  const [targetOpen, setTargetOpen] = useState(false);
  const [target, setTarget] = useState({
    mode: "existing",
    company_id: "",
    name: "",
    return_form: "1120-S",
  });
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (deal) {
      setDates(deal.dates);
      setDesc(deal.description);
    }
  }, [deal]);
  useEffect(() => {
    get<HomeData>("/home")
      .then(setHome)
      .catch(() => undefined);
  }, []);
  const candidates = useMemo(
    () =>
      [...(home?.families ?? []), ...(home?.companies ?? [])].filter(
        (r) => !deal?.parties.some((p) => p.id === r.id),
      ),
    [home, deal],
  );

  async function save(body: Record<string, unknown>, msg = "Saved.") {
    setBusy(true);
    try {
      setDeal(await patch<Deal>(`${base}/deal`, body));
      toast.success(msg);
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy(false);
    }
  }

  async function addParty() {
    try {
      setDeal(await post<Deal>(`${base}/deal/parties`, { record_id: partyId }));
      setPartyOpen(false);
      setPartyId("");
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  async function removeParty(id: string) {
    try {
      await del(`${base}/deal/parties/${id}`);
      setDeal(await get<Deal>(`${base}/deal`));
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  async function saveTarget() {
    try {
      const body =
        target.mode === "existing"
          ? { company_id: target.company_id }
          : {
              new_target: {
                name: target.name,
                return_form: target.return_form,
              },
            };
      setDeal(await put<Deal>(`${base}/deal/target`, body));
      setTargetOpen(false);
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  async function promote() {
    try {
      setDeal(await post<Deal>(`${base}/deal/promote`));
      toast.success("The target is now a company owned by the buying family.");
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  const stageIdx = deal
    ? deal.stages.findIndex((s) => s.key === deal.stage)
    : -1;
  return (
    <>
      <ClientHeader tenantId={tenantId} name={ws?.name} />
      <main className="mx-auto max-w-6xl space-y-6 px-4 py-8 sm:px-6">
        {error && <Alert tone="bad">{error}</Alert>}
        {!deal && !error && <Spinner />}
        {deal && (
          <>
            <Card
              title={`${SIDE_LABEL[deal.side]} deal`}
              description="Click a stage to move the deal. Stages differ for buyside and sellside."
              actions={
                <>
                  <Badge tone={deal.status === "active" ? "good" : "neutral"}>
                    {deal.status === "active"
                      ? "Active"
                      : deal.status === "closed"
                        ? "Closed"
                        : "Terminated"}
                  </Badge>
                  {canEdit && (
                    <Select
                      aria-label="Deal status"
                      className="w-40"
                      value={deal.status}
                      onChange={(e) => void save({ status: e.target.value })}
                    >
                      <option value="active">Active</option>
                      <option value="closed">Closed</option>
                      <option value="terminated">Terminated</option>
                    </Select>
                  )}
                </>
              }
            >
              <ol className="flex flex-wrap gap-2">
                {deal.stages.map((s, i) => (
                  <li key={s.key}>
                    <button
                      disabled={!canEdit || busy}
                      onClick={() =>
                        void save({ stage: s.key }, `Moved to ${s.label}.`)
                      }
                      className={cx(
                        "flex items-center gap-2 rounded-full border px-3 py-1.5 text-sm font-medium",
                        i < stageIdx &&
                          "border-emerald-200 bg-emerald-50 text-emerald-700",
                        i === stageIdx &&
                          "border-brand-600 bg-brand-600 text-white",
                        i > stageIdx &&
                          "border-slate-200 text-slate-500 hover:bg-slate-50",
                      )}
                    >
                      {i < stageIdx && (
                        <Check className="h-3.5 w-3.5" aria-hidden />
                      )}
                      {s.label}
                    </button>
                  </li>
                ))}
              </ol>
            </Card>

            <div className="grid gap-6 md:grid-cols-2">
              <Card
                title="Target"
                actions={
                  canManage &&
                  !deal.target && (
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => setTargetOpen(true)}
                    >
                      Set target
                    </Button>
                  )
                }
              >
                {deal.target ? (
                  <div className="space-y-2 text-sm">
                    <p className="flex items-center gap-2 font-medium">
                      <Building2
                        className="h-4 w-4 text-slate-400"
                        aria-hidden
                      />
                      {deal.target.name}
                      {deal.target.deal_only && (
                        <Badge tone="info">Kept in this deal</Badge>
                      )}
                    </p>
                    <p className="text-slate-500">
                      {RETURN_FORMS.find(
                        (r) => r.value === deal.target?.return_form,
                      )?.label ?? ""}
                      {deal.target.deal_only
                        ? ". The deal team keeps its books under Target books."
                        : ". Its books come from the company record."}
                    </p>
                    {deal.target.deal_only &&
                      deal.side === "buy" &&
                      deal.status === "closed" &&
                      canManage && (
                        <Button size="sm" onClick={() => void promote()}>
                          Make it a company owned by the buyer
                        </Button>
                      )}
                  </div>
                ) : (
                  <p className="text-sm text-slate-500">No target yet.</p>
                )}
              </Card>

              <Card
                title={
                  deal.side === "sell" ? "Client: sellers" : "Client: buyers"
                }
                description="The deal team can read these records. Their own teams do not see this deal."
                actions={
                  canManage && (
                    <Button
                      size="sm"
                      variant="secondary"
                      icon={<Plus className="h-4 w-4" />}
                      onClick={() => setPartyOpen(true)}
                    >
                      Add
                    </Button>
                  )
                }
                padded={false}
              >
                <ul className="divide-y divide-slate-100">
                  {deal.parties.map((p) => (
                    <li
                      key={p.id}
                      className="flex items-center gap-3 px-5 py-3 text-sm"
                    >
                      {p.kind === "family" ? (
                        <Users className="h-4 w-4 text-slate-400" />
                      ) : (
                        <Building2 className="h-4 w-4 text-slate-400" />
                      )}
                      <Link
                        href={
                          p.kind === "family"
                            ? `/t/${p.id}`
                            : `/t/${p.id}/finance`
                        }
                        className="flex-1 truncate hover:underline"
                      >
                        {p.name}
                      </Link>
                      <span className="text-xs text-slate-500">
                        {p.kind === "family" ? "Family" : "Company"}
                      </span>
                      {canManage && (
                        <button
                          aria-label={`Remove ${p.name}`}
                          onClick={() => void removeParty(p.id)}
                          className="text-slate-400 hover:text-rose-600"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      )}
                    </li>
                  ))}
                  {deal.parties.length === 0 && (
                    <li className="px-5 py-3 text-sm text-slate-500">
                      None linked yet.
                    </li>
                  )}
                </ul>
              </Card>
            </div>

            <Card
              title="Key dates and notes"
              actions={
                canEdit && (
                  <Button
                    size="sm"
                    loading={busy}
                    onClick={() => void save({ dates, description: desc })}
                  >
                    Save
                  </Button>
                )
              }
            >
              <div className="grid gap-4 sm:grid-cols-3 lg:grid-cols-5">
                {DATE_FIELDS.map((f) => (
                  <Field key={f.key} label={f.label} htmlFor={`d-${f.key}`}>
                    <Input
                      id={`d-${f.key}`}
                      type="date"
                      disabled={!canEdit}
                      value={dates[f.key] ?? ""}
                      onChange={(e) =>
                        setDates({ ...dates, [f.key]: e.target.value })
                      }
                    />
                  </Field>
                ))}
              </div>
              <div className="mt-4">
                <Field label="Notes" htmlFor="desc">
                  <textarea
                    id="desc"
                    rows={4}
                    disabled={!canEdit}
                    className="block w-full rounded-md border border-slate-300 px-3 py-2 text-sm shadow-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/30"
                    value={desc}
                    onChange={(e) => setDesc(e.target.value)}
                  />
                </Field>
              </div>
            </Card>
          </>
        )}
      </main>

      <Modal
        open={partyOpen}
        onOpenChange={setPartyOpen}
        title="Add a client record"
        description="Gives the deal team read access. You need Manager or Partner on the record."
        footer={
          <>
            <Button variant="secondary" onClick={() => setPartyOpen(false)}>
              Cancel
            </Button>
            <Button disabled={!partyId} onClick={() => void addParty()}>
              Add
            </Button>
          </>
        }
      >
        <Field label="Family or company" htmlFor="party">
          <Select
            id="party"
            value={partyId}
            onChange={(e) => setPartyId(e.target.value)}
          >
            <option value="">Choose</option>
            {candidates.map((r) => (
              <option key={r.id} value={r.id}>
                {r.name} ({r.kind === "family" ? "family" : "company"})
              </option>
            ))}
          </Select>
        </Field>
      </Modal>

      <Modal
        open={targetOpen}
        onOpenChange={setTargetOpen}
        title="Set target"
        footer={
          <>
            <Button variant="secondary" onClick={() => setTargetOpen(false)}>
              Cancel
            </Button>
            <Button onClick={() => void saveTarget()}>Save</Button>
          </>
        }
      >
        <div className="space-y-4">
          {deal?.side === "buy" && (
            <Field label="Target" htmlFor="tm">
              <Select
                id="tm"
                value={target.mode}
                onChange={(e) => setTarget({ ...target, mode: e.target.value })}
              >
                <option value="existing">
                  A company the firm already serves
                </option>
                <option value="new">
                  A new company (kept inside this deal)
                </option>
              </Select>
            </Field>
          )}
          {target.mode === "existing" ? (
            <Field label="Company" htmlFor="tc">
              <Select
                id="tc"
                value={target.company_id}
                onChange={(e) =>
                  setTarget({ ...target, company_id: e.target.value })
                }
              >
                <option value="">Choose</option>
                {(home?.companies ?? []).map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </Select>
            </Field>
          ) : (
            <div className="grid grid-cols-2 gap-3">
              <Field label="Name" htmlFor="tn">
                <Input
                  id="tn"
                  value={target.name}
                  onChange={(e) =>
                    setTarget({ ...target, name: e.target.value })
                  }
                />
              </Field>
              <Field label="Return" htmlFor="tf">
                <Select
                  id="tf"
                  value={target.return_form}
                  onChange={(e) =>
                    setTarget({ ...target, return_form: e.target.value })
                  }
                >
                  {RETURN_FORMS.map((r) => (
                    <option key={r.value} value={r.value}>
                      {r.label}
                    </option>
                  ))}
                </Select>
              </Field>
            </div>
          )}
        </div>
      </Modal>
    </>
  );
}
