"use client";

import {
  Building2,
  Check,
  CheckCircle2,
  Circle,
  Link2,
  Network,
  Pencil,
  Plus,
  RefreshCw,
  Trash2,
  Unplug,
  Users,
  X,
} from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import ConfirmDialog, { type ConfirmRequest } from "@/components/ConfirmDialog";
import { usePlan } from "@/components/plan/PlanContext";
import StepPage from "@/components/plan/StepPage";
import {
  Alert,
  Badge,
  Button,
  ButtonLink,
  Card,
  EmptyState,
  Field,
  GatedButton,
  Input,
  Modal,
  Select,
  cx,
} from "@/components/ui";
import { del, get, patch, post } from "@/lib/api";
import {
  BOOKS_SOURCES,
  FILING_STATUS,
  MONTHS,
  QBO_STATUS,
  RETURN_FORMS,
  STATES,
  friendly,
  pct,
} from "@/lib/format";
import type { Entity, OutsideOwner, Ownership, Taxpayer } from "@/lib/types";

const QBO_RESULTS: Record<string, { ok: boolean; text: string }> = {
  connected: { ok: true, text: "QuickBooks connected." },
  cancelled: { ok: false, text: "QuickBooks connection was cancelled." },
  invalid_state: {
    ok: false,
    text: "The connection link expired or was already used. Try again.",
  },
  realm_in_use: {
    ok: false,
    text: "That QuickBooks company is already connected to another entity.",
  },
  token_exchange_failed: {
    ok: false,
    text: "Intuit did not accept the authorization. Try again.",
  },
  different_realm_connected: {
    ok: false,
    text: "A different QuickBooks company is connected. Disconnect it first.",
  },
};

function Setup() {
  const { base, status, refresh, canSetup, canConnect, tenantId } = usePlan();
  const params = useSearchParams();
  const router = useRouter();
  const [entities, setEntities] = useState<Entity[]>([]);
  const [taxpayers, setTaxpayers] = useState<Taxpayer[]>([]);
  const [owners, setOwners] = useState<Ownership[]>([]);
  const [outside, setOutside] = useState<OutsideOwner[]>([]);
  const [busy, setBusy] = useState("");
  const [modal, setModal] = useState<"" | "entity" | "owner" | "share">("");
  const [editEntity, setEditEntity] = useState<Entity | null>(null);
  const [editOwner, setEditOwner] = useState<Taxpayer | null>(null);
  const [confirmReq, setConfirmReq] = useState<ConfirmRequest | null>(null);
  const [sharePct, setSharePct] = useState<{
    id: string;
    value: string;
  } | null>(null);

  const load = useCallback(async () => {
    const [e, t, o, x] = await Promise.all([
      get<Entity[]>(`${base}/entities`),
      get<Taxpayer[]>(`${base}/taxpayers`),
      get<Ownership[]>(`${base}/ownership`),
      get<OutsideOwner[]>(`${base}/outside-owners`),
    ]);
    setEntities(e);
    setTaxpayers(t);
    setOwners(o);
    setOutside(x);
  }, [base]);
  useEffect(() => {
    load().catch((e: unknown) => toast.error(friendly(e)));
  }, [load]);

  // Result of the QuickBooks round trip.
  useEffect(() => {
    const q = params.get("qbo");
    if (!q) return;
    const r = QBO_RESULTS[q] ?? { ok: false, text: `QuickBooks: ${q}` };
    if (r.ok) toast.success(r.text);
    else toast.error(r.text);
    router.replace(window.location.pathname);
  }, [params, router]);

  const reload = async () => {
    await Promise.all([load(), refresh()]);
  };

  async function run(key: string, fn: () => Promise<unknown>, ok?: string) {
    setBusy(key);
    try {
      await fn();
      if (ok) toast.success(ok);
      await reload();
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy("");
    }
  }

  async function connect(entityId: string) {
    setBusy(`connect-${entityId}`);
    try {
      const r = await post<{ authorize_url: string }>(
        `${base}/entities/${entityId}/qbo/connect`,
      );
      window.location.assign(r.authorize_url);
    } catch (e) {
      toast.error(friendly(e));
      setBusy("");
    }
  }

  const name = (id: string) =>
    taxpayers.find((t) => t.id === id)?.display_name ??
    entities.find((e) => e.id === id)?.legal_name ??
    outside.find((x) => x.id === id)?.name ??
    "Owner";
  const statusEnt = (id: string) => status.entities.find((e) => e.id === id);
  const allOwned =
    entities.length > 0 &&
    entities.every((e) => statusEnt(e.id)?.ownership_pct === "100");
  const allBooks =
    entities.length > 0 &&
    entities.every(
      (e) =>
        e.books_source !== "qbo" ||
        e.qbo_status === "connected" ||
        statusEnt(e.id)?.committed_batch_id,
    );
  const checklist = [
    { label: "Add entities", done: entities.length > 0 },
    { label: "Add owners", done: taxpayers.length > 0 },
    { label: "Ownership totals 100% per entity", done: allOwned },
    { label: "Books source ready", done: allBooks },
  ];
  const setupNote = !canSetup
    ? "Only a Manager, Partner or Admin can change setup."
    : undefined;

  return (
    <StepPage step="setup">
      <Card>
        <ol className="grid gap-3 sm:grid-cols-4">
          {checklist.map((c, i) => (
            <li key={c.label} className="flex items-center gap-2 text-sm">
              {c.done ? (
                <CheckCircle2
                  className="h-5 w-5 shrink-0 text-emerald-600"
                  aria-hidden
                />
              ) : (
                <Circle
                  className="h-5 w-5 shrink-0 text-slate-300"
                  aria-hidden
                />
              )}
              <span className={c.done ? "text-slate-500" : "font-medium"}>
                <span className="sr-only">{c.done ? "Done: " : "To do: "}</span>
                {i + 1}. {c.label}
              </span>
            </li>
          ))}
        </ol>
      </Card>

      <Card
        title="Entities and books"
        description="Pick where each entity's books come from: QuickBooks, a file import or manual entry. Only an Admin can connect QuickBooks."
        actions={
          <GatedButton
            variant="secondary"
            size="sm"
            reason={setupNote}
            icon={<Plus className="h-4 w-4" />}
            onClick={() => setModal("entity")}
          >
            Add entity
          </GatedButton>
        }
        padded={entities.length === 0}
      >
        {entities.length === 0 ? (
          <EmptyState
            icon={<Building2 className="h-7 w-7" />}
            title="No entities yet"
            description="Add each S corporation, partnership or C corporation this plan covers."
          />
        ) : (
          <table className="table-base">
            <thead>
              <tr>
                <th>Entity</th>
                <th>Return</th>
                <th>Year end</th>
                <th>Ownership</th>
                <th>Books from</th>
                <th className="w-0">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {entities.map((e) => {
                const se = statusEnt(e.id);
                const q = QBO_STATUS[e.qbo_status] ?? {
                  label: e.qbo_status,
                  tone: "neutral" as const,
                };
                const isQbo = e.books_source === "qbo";
                const live =
                  isQbo &&
                  (e.qbo_status === "connected" ||
                    e.qbo_status === "needs_reauth");
                const srcLabel =
                  BOOKS_SOURCES.find((b) => b.value === e.books_source)
                    ?.short ?? e.books_source;
                const connectReason = !canConnect
                  ? "Only an Admin can connect QuickBooks."
                  : undefined;
                return (
                  <tr key={e.id}>
                    <td className="font-medium">{e.legal_name}</td>
                    <td>
                      {canSetup ? (
                        <Select
                          aria-label={`Return for ${e.legal_name}`}
                          className="w-auto py-1 text-sm"
                          value={e.return_form}
                          disabled={busy === `rf-${e.id}`}
                          onChange={(ev) => {
                            const next = ev.target.value;
                            if (
                              confirm(
                                `Change ${e.legal_name} to Form ${next}? Run the calculation again afterward.`,
                              )
                            ) {
                              void run(
                                `rf-${e.id}`,
                                () =>
                                  patch(`${base}/entities/${e.id}`, {
                                    return_form: next,
                                  }),
                                "Return updated.",
                              );
                            }
                          }}
                        >
                          {RETURN_FORMS.map((r) => (
                            <option key={r.value} value={r.value}>
                              Form {r.value}
                            </option>
                          ))}
                        </Select>
                      ) : (
                        <>Form {e.return_form}</>
                      )}
                    </td>
                    <td>{MONTHS[e.fye_month - 1]}</td>
                    <td>
                      <Badge
                        tone={se?.ownership_pct === "100" ? "good" : "warn"}
                      >
                        {pct(se?.ownership_pct ?? "0")}
                      </Badge>
                    </td>
                    <td>
                      {canSetup ? (
                        <Select
                          aria-label={`Books source for ${e.legal_name}`}
                          className="w-auto py-1 text-sm"
                          value={e.books_source}
                          disabled={busy === `bs-${e.id}`}
                          onChange={(ev) => {
                            const next = ev.target.value;
                            const nextLabel =
                              BOOKS_SOURCES.find((b) => b.value === next)
                                ?.short ?? next;
                            if (
                              confirm(
                                `Get ${e.legal_name}'s books from ${nextLabel}? Books already on file stay until you replace them.`,
                              )
                            ) {
                              void run(
                                `bs-${e.id}`,
                                () =>
                                  patch(`${base}/entities/${e.id}`, {
                                    books_source: next,
                                  }),
                                "Books source updated.",
                              );
                            }
                          }}
                        >
                          {BOOKS_SOURCES.map((b) => (
                            <option key={b.value} value={b.value}>
                              {b.short}
                            </option>
                          ))}
                        </Select>
                      ) : (
                        <span className="text-sm">{srcLabel}</span>
                      )}
                      {isQbo && (
                        <div className="mt-1">
                          <Badge tone={q.tone}>{q.label}</Badge>
                        </div>
                      )}
                      {!isQbo && !se?.committed_batch_id && (
                        <p className="mt-1 text-xs text-slate-500">
                          Add the trial balance in Books.
                        </p>
                      )}
                      {se?.committed_batch_id &&
                        isQbo &&
                        e.qbo_status !== "connected" && (
                          <p className="mt-1 text-xs text-slate-500">
                            Committed books on file
                          </p>
                        )}
                    </td>
                    <td>
                      <div className="flex justify-end gap-2">
                        {canSetup && (
                          <>
                            <Button
                              size="sm"
                              variant="ghost"
                              icon={<Pencil className="h-4 w-4" />}
                              aria-label={`Edit ${e.legal_name}`}
                              onClick={() => setEditEntity(e)}
                            >
                              Edit
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              icon={<Trash2 className="h-4 w-4" />}
                              aria-label={`Delete ${e.legal_name}`}
                              onClick={() =>
                                setConfirmReq({
                                  title: `Delete ${e.legal_name}?`,
                                  body: (
                                    <p>
                                      This removes the entity, its ownership
                                      shares, its books and mappings, and its
                                      overrides in every plan. Past PDFs keep
                                      their numbers. This can&apos;t be undone.
                                      {live && " Disconnect QuickBooks first."}
                                    </p>
                                  ),
                                  typeToConfirm: e.legal_name,
                                  run: async () => {
                                    await del(`${base}/entities/${e.id}`);
                                    toast.success(`${e.legal_name} deleted.`);
                                    await reload();
                                  },
                                })
                              }
                            />
                          </>
                        )}
                        {isQbo && e.qbo_status !== "connected" && (
                          <GatedButton
                            size="sm"
                            reason={connectReason}
                            loading={busy === `connect-${e.id}`}
                            icon={<Link2 className="h-4 w-4" />}
                            onClick={() => void connect(e.id)}
                          >
                            {e.qbo_status === "needs_reauth"
                              ? "Reconnect"
                              : "Connect"}
                          </GatedButton>
                        )}
                        {isQbo &&
                          e.qbo_status === "connected" &&
                          canConnect && (
                            <Button
                              size="sm"
                              variant="secondary"
                              loading={busy === `refresh-${e.id}`}
                              icon={<RefreshCw className="h-4 w-4" />}
                              onClick={() =>
                                void run(
                                  `refresh-${e.id}`,
                                  () =>
                                    post(
                                      `${base}/entities/${e.id}/qbo/refresh`,
                                    ),
                                  "Token refresh queued.",
                                )
                              }
                            >
                              Refresh token now
                            </Button>
                          )}
                        {live && canConnect && (
                          <Button
                            size="sm"
                            variant="danger"
                            loading={busy === `disc-${e.id}`}
                            icon={<Unplug className="h-4 w-4" />}
                            onClick={() => {
                              if (
                                confirm(
                                  `Disconnect QuickBooks for ${e.legal_name}? The token is revoked at Intuit.`,
                                )
                              ) {
                                void run(
                                  `disc-${e.id}`,
                                  () =>
                                    post(
                                      `${base}/entities/${e.id}/qbo/disconnect`,
                                    ),
                                  "QuickBooks disconnected.",
                                );
                              }
                            }}
                          >
                            Disconnect
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </Card>

      <div className="grid gap-5 xl:grid-cols-2">
        <Card
          title="Owners"
          description="The individuals or couples who file a 1040."
          actions={
            <GatedButton
              variant="secondary"
              size="sm"
              reason={setupNote}
              icon={<Plus className="h-4 w-4" />}
              onClick={() => setModal("owner")}
            >
              Add owner
            </GatedButton>
          }
          padded={taxpayers.length === 0}
        >
          {taxpayers.length === 0 ? (
            <EmptyState
              icon={<Users className="h-7 w-7" />}
              title="No owners yet"
            />
          ) : (
            <table className="table-base">
              <thead>
                <tr>
                  <th>Owner</th>
                  <th>Filing status</th>
                  <th className="w-0">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {taxpayers.map((t) => (
                  <tr key={t.id}>
                    <td className="font-medium">{t.display_name}</td>
                    <td>
                      {FILING_STATUS[t.filing_status] ?? t.filing_status}
                      {t.state ? `, ${t.state}` : ""}
                    </td>
                    <td>
                      {canSetup && (
                        <div className="flex justify-end gap-1">
                          <Button
                            size="sm"
                            variant="ghost"
                            icon={<Pencil className="h-4 w-4" />}
                            aria-label={`Edit ${t.display_name}`}
                            onClick={() => setEditOwner(t)}
                          />
                          <Button
                            size="sm"
                            variant="ghost"
                            icon={<Trash2 className="h-4 w-4" />}
                            aria-label={`Delete ${t.display_name}`}
                            onClick={() =>
                              setConfirmReq({
                                title: `Delete ${t.display_name}?`,
                                body: (
                                  <p>
                                    This removes the owner, their ownership
                                    shares and their W-2 wage entries in every
                                    plan. This can&apos;t be undone.
                                  </p>
                                ),
                                run: async () => {
                                  await del(`${base}/taxpayers/${t.id}`);
                                  toast.success(`${t.display_name} deleted.`);
                                  await reload();
                                },
                              })
                            }
                          />
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>

        <Card
          title="Ownership"
          description="Profit share per entity. Each entity must total 100%. Owners can be people or other entities."
          actions={
            <>
            <ButtonLink
              variant="secondary"
              size="sm"
              href={`/t/${tenantId}/structure`}
              icon={<Network className="h-4 w-4" />}
            >
              Structure designer
            </ButtonLink>
            <GatedButton
              variant="secondary"
              size="sm"
              reason={
                setupNote ??
                (entities.length === 0 || taxpayers.length === 0
                  ? "Add an entity and an owner first."
                  : undefined)
              }
              icon={<Plus className="h-4 w-4" />}
              onClick={() => setModal("share")}
            >
              Add share
            </GatedButton>
            </>
          }
        >
          {entities.length === 0 && (
            <p className="text-sm text-slate-500">Add an entity first.</p>
          )}
          <div className="space-y-4">
            {entities.map((e) => {
              const shares = owners.filter((o) => o.owned_entity_id === e.id);
              const total = Number(statusEnt(e.id)?.ownership_pct ?? 0);
              return (
                <div key={e.id}>
                  <div className="mb-1.5 flex items-center justify-between text-sm">
                    <span className="font-medium">{e.legal_name}</span>
                    <span
                      className={cx(
                        "tabular-nums",
                        total === 100 ? "text-emerald-700" : "text-amber-700",
                      )}
                    >
                      {pct(total)} of 100%
                    </span>
                  </div>
                  <div
                    className="h-1.5 overflow-hidden rounded-full bg-slate-100"
                    aria-hidden
                  >
                    <div
                      className={cx(
                        "h-full rounded-full",
                        total === 100 ? "bg-emerald-500" : "bg-amber-400",
                      )}
                      style={{ width: `${Math.min(total, 100)}%` }}
                    />
                  </div>
                  <ul className="mt-2 space-y-1">
                    {shares.map((o) => (
                      <li
                        key={o.id}
                        className="flex items-center justify-between rounded-md bg-slate-50 px-3 py-1.5 text-sm"
                      >
                        <span>{name(o.owner_id)}</span>
                        <span className="flex items-center gap-2">
                          {sharePct?.id === o.id ? (
                            <form
                              className="flex items-center gap-1"
                              onSubmit={(ev) => {
                                ev.preventDefault();
                                const v = sharePct.value;
                                void run(
                                  `own-${o.id}`,
                                  () =>
                                    patch(`${base}/ownership/${o.id}`, {
                                      profit_pct: v,
                                    }),
                                  "Share updated.",
                                ).then(() => setSharePct(null));
                              }}
                            >
                              <Input
                                autoFocus
                                aria-label={`Percent for ${name(o.owner_id)}`}
                                inputMode="decimal"
                                className="h-7 w-20 text-right"
                                value={sharePct.value}
                                onChange={(ev) =>
                                  setSharePct({
                                    id: o.id,
                                    value: ev.target.value,
                                  })
                                }
                              />
                              <button
                                type="submit"
                                className="rounded p-1 text-emerald-600 hover:bg-white"
                                aria-label="Save percent"
                              >
                                <Check className="h-3.5 w-3.5" />
                              </button>
                              <button
                                type="button"
                                className="rounded p-1 text-slate-400 hover:bg-white"
                                aria-label="Cancel"
                                onClick={() => setSharePct(null)}
                              >
                                <X className="h-3.5 w-3.5" />
                              </button>
                            </form>
                          ) : (
                            <span className="tabular-nums">
                              {pct(o.profit_pct)}
                            </span>
                          )}
                          {canSetup && sharePct?.id !== o.id && (
                            <button
                              className="rounded p-1 text-slate-400 hover:bg-white hover:text-slate-700"
                              aria-label={`Change percent for ${name(o.owner_id)} in ${e.legal_name}`}
                              onClick={() =>
                                setSharePct({
                                  id: o.id,
                                  value: String(Number(o.profit_pct)),
                                })
                              }
                            >
                              <Pencil className="h-3.5 w-3.5" />
                            </button>
                          )}
                          {canSetup && sharePct?.id !== o.id && (
                            <button
                              className="rounded p-1 text-slate-400 hover:bg-white hover:text-rose-600"
                              aria-label={`Remove ${name(o.owner_id)} from ${e.legal_name}`}
                              onClick={() =>
                                void run(
                                  `own-${o.id}`,
                                  () => del(`${base}/ownership/${o.id}`),
                                  "Share removed.",
                                )
                              }
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          )}
                        </span>
                      </li>
                    ))}
                    {shares.length === 0 && (
                      <li className="text-xs text-slate-500">
                        No owners assigned.
                      </li>
                    )}
                  </ul>
                </div>
              );
            })}
          </div>
        </Card>
      </div>

      <EntityModal
        open={modal === "entity"}
        onClose={() => setModal("")}
        onSaved={reload}
      />
      <EntityModal
        open={editEntity !== null}
        editing={editEntity}
        onClose={() => setEditEntity(null)}
        onSaved={reload}
      />
      <OwnerModal
        open={modal === "owner"}
        onClose={() => setModal("")}
        onSaved={reload}
      />
      <OwnerModal
        open={editOwner !== null}
        editing={editOwner}
        onClose={() => setEditOwner(null)}
        onSaved={reload}
      />
      <ConfirmDialog request={confirmReq} onClose={() => setConfirmReq(null)} />
      <ShareModal
        open={modal === "share"}
        onClose={() => setModal("")}
        onSaved={reload}
        entities={entities}
        taxpayers={taxpayers}
        outside={outside}
        totals={Object.fromEntries(
          status.entities.map((e) => [e.id, Number(e.ownership_pct)]),
        )}
      />
    </StepPage>
  );
}

function useSave(onSaved: () => Promise<void>, onClose: () => void) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  async function save(fn: () => Promise<unknown>, ok: string) {
    setSaving(true);
    setError("");
    try {
      await fn();
      toast.success(ok);
      onClose();
      await onSaved();
    } catch (e) {
      setError(friendly(e));
    } finally {
      setSaving(false);
    }
  }
  return { saving, error, save, setError };
}

function ModalFooter({
  form,
  saving,
  onClose,
  label,
}: {
  form: string;
  saving: boolean;
  onClose: () => void;
  label: string;
}) {
  return (
    <>
      <Button variant="secondary" onClick={onClose}>
        Cancel
      </Button>
      <Button type="submit" form={form} loading={saving}>
        {label}
      </Button>
    </>
  );
}

function EntityModal({
  open,
  editing,
  onClose,
  onSaved,
}: {
  open: boolean;
  editing?: Entity | null;
  onClose: () => void;
  onSaved: () => Promise<void>;
}) {
  const { base } = usePlan();
  const blank = {
    legal_name: "",
    fye_month: "12",
    return_form: "1120-S",
    books_source: "qbo",
    ein: "",
    clear_ein: false,
    state: "",
    sstb: false,
    ptet_elected: false,
  };
  const [f, setF] = useState(blank);
  const { saving, error, save } = useSave(onSaved, onClose);
  useEffect(() => {
    if (!open) return;
    setF(
      editing
        ? {
            legal_name: editing.legal_name,
            fye_month: String(editing.fye_month),
            return_form: editing.return_form,
            books_source: editing.books_source,
            ein: "",
            clear_ein: false,
            state: editing.state ?? "",
            sstb: editing.sstb ?? false,
            ptet_elected: editing.ptet_elected ?? false,
          }
        : blank,
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, editing]);
  const label = editing ? "Save changes" : "Add entity";
  return (
    <Modal
      open={open}
      onOpenChange={(o) => !o && onClose()}
      title={editing ? `Edit ${editing.legal_name}` : "Add entity"}
      description={
        editing
          ? "Changing the year end or return type means running the calculation again."
          : "S corporations, partnerships and C corporations. Books can come from QuickBooks, a file or manual entry."
      }
      footer={
        <ModalFooter
          form="f-entity"
          saving={saving}
          onClose={onClose}
          label={label}
        />
      }
    >
      <form
        id="f-entity"
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          void save(
            async () => {
              if (editing) {
                const body: Record<string, unknown> = {};
                if (f.legal_name.trim() !== editing.legal_name)
                  body.legal_name = f.legal_name;
                if (Number(f.fye_month) !== editing.fye_month)
                  body.fye_month = Number(f.fye_month);
                if (f.return_form !== editing.return_form)
                  body.return_form = f.return_form;
                if (f.books_source !== editing.books_source)
                  body.books_source = f.books_source;
                if (f.state !== (editing.state ?? "")) body.state = f.state;
                if (f.sstb !== editing.sstb) body.sstb = f.sstb;
                if (f.ptet_elected !== editing.ptet_elected)
                  body.ptet_elected = f.ptet_elected;
                if (f.ein.trim()) body.ein = f.ein.trim();
                else if (f.clear_ein) body.ein = "";
                if (Object.keys(body).length === 0) return;
                await patch(`${base}/entities/${editing.id}`, body);
              } else {
                await post(`${base}/entities`, {
                  legal_name: f.legal_name,
                  fye_month: Number(f.fye_month),
                  return_form: f.return_form,
                  books_source: f.books_source,
                  state: f.state,
                  sstb: f.sstb,
                  ptet_elected: f.ptet_elected,
                  ...(f.ein.trim() ? { ein: f.ein.trim() } : {}),
                });
                setF(blank);
              }
            },
            editing ? "Entity updated." : "Entity added.",
          );
        }}
      >
        <Field label="Legal name" htmlFor="en">
          <Input
            id="en"
            autoFocus
            required
            value={f.legal_name}
            onChange={(e) => setF({ ...f, legal_name: e.target.value })}
          />
        </Field>
        <Field label="Return" htmlFor="rf">
          <Select
            id="rf"
            value={f.return_form}
            onChange={(e) => setF({ ...f, return_form: e.target.value })}
          >
            {RETURN_FORMS.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Books from" htmlFor="bs">
          <Select
            id="bs"
            value={f.books_source}
            onChange={(e) => setF({ ...f, books_source: e.target.value })}
          >
            {BOOKS_SOURCES.map((b) => (
              <option key={b.value} value={b.value}>
                {b.label}
              </option>
            ))}
          </Select>
        </Field>
        <div className="grid grid-cols-2 gap-4">
          <Field label="Fiscal year end" htmlFor="fye">
            <Select
              id="fye"
              value={f.fye_month}
              onChange={(e) => setF({ ...f, fye_month: e.target.value })}
            >
              {MONTHS.map((m, i) => (
                <option key={m} value={i + 1}>
                  {m}
                </option>
              ))}
            </Select>
          </Field>
          <Field
            label="EIN (optional)"
            htmlFor="ein"
            hint={
              editing
                ? editing.ein_on_file
                  ? "On file. Enter a new one to replace it."
                  : "None on file."
                : "Stored encrypted."
            }
          >
            <Input
              id="ein"
              placeholder="12-3456789"
              autoComplete="off"
              value={f.ein}
              onChange={(e) => setF({ ...f, ein: e.target.value })}
            />
          </Field>
        </div>
        <Field
          label="State"
          htmlFor="est"
          hint="Maryland, Virginia and DC entity taxes are modeled."
        >
          <Select
            id="est"
            value={f.state}
            onChange={(e) => setF({ ...f, state: e.target.value })}
          >
            {STATES.map((x) => (
              <option key={x.value} value={x.value}>
                {x.label}
              </option>
            ))}
          </Select>
        </Field>
        <label className="flex items-start gap-2 text-sm text-slate-700">
          <input
            type="checkbox"
            className="mt-0.5"
            checked={f.sstb}
            onChange={(e) => setF({ ...f, sstb: e.target.checked })}
          />
          <span>
            Specified service trade or business (health, law, accounting,
            consulting and similar), Sec. 199A(d)(2)
          </span>
        </label>
        {(f.state === "MD" || f.state === "VA") &&
          (f.return_form === "1120-S" || f.return_form === "1065") && (
            <label className="flex items-start gap-2 text-sm text-slate-700">
              <input
                type="checkbox"
                className="mt-0.5"
                checked={f.ptet_elected}
                onChange={(e) =>
                  setF({ ...f, ptet_elected: e.target.checked })
                }
              />
              <span>Pass-through entity tax elected for this year</span>
            </label>
          )}
        {editing?.ein_on_file && !f.ein.trim() && (
          <label className="flex items-center gap-2 text-sm text-slate-700">
            <input
              type="checkbox"
              checked={f.clear_ein}
              onChange={(e) => setF({ ...f, clear_ein: e.target.checked })}
            />
            Remove the EIN on file
          </label>
        )}
        {error && <Alert tone="bad">{error}</Alert>}
      </form>
    </Modal>
  );
}

function OwnerModal({
  open,
  editing,
  onClose,
  onSaved,
}: {
  open: boolean;
  editing?: Taxpayer | null;
  onClose: () => void;
  onSaved: () => Promise<void>;
}) {
  const { base } = usePlan();
  const [f, setF] = useState({
    display_name: "",
    filing_status: "mfj",
    state: "",
  });
  const { saving, error, save } = useSave(onSaved, onClose);
  useEffect(() => {
    if (open)
      setF(
        editing
          ? {
              display_name: editing.display_name,
              filing_status: editing.filing_status,
              state: editing.state ?? "",
            }
          : { display_name: "", filing_status: "mfj", state: "" },
      );
  }, [open, editing]);
  return (
    <Modal
      open={open}
      onOpenChange={(o) => !o && onClose()}
      title={editing ? `Edit ${editing.display_name}` : "Add owner"}
      description="Use the name as it appears on the 1040."
      footer={
        <ModalFooter
          form="f-owner"
          saving={saving}
          onClose={onClose}
          label={editing ? "Save changes" : "Add owner"}
        />
      }
    >
      <form
        id="f-owner"
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          const body = {
            ...f,
            type: f.filing_status === "mfj" ? "couple" : "individual",
          };
          void save(
            async () => {
              if (editing) {
                await patch(`${base}/taxpayers/${editing.id}`, body);
              } else {
                await post(`${base}/taxpayers`, body);
                setF({ display_name: "", filing_status: "mfj", state: "" });
              }
            },
            editing ? "Owner updated." : "Owner added.",
          );
        }}
      >
        <Field label="Name" htmlFor="on">
          <Input
            id="on"
            autoFocus
            required
            value={f.display_name}
            onChange={(e) => setF({ ...f, display_name: e.target.value })}
          />
        </Field>
        <Field label="Filing status" htmlFor="fs">
          <Select
            id="fs"
            value={f.filing_status}
            onChange={(e) => setF({ ...f, filing_status: e.target.value })}
          >
            {Object.entries(FILING_STATUS).map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="State of residence" htmlFor="ost">
          <Select
            id="ost"
            value={f.state}
            onChange={(e) => setF({ ...f, state: e.target.value })}
          >
            {STATES.map((x) => (
              <option key={x.value} value={x.value}>
                {x.label}
              </option>
            ))}
          </Select>
        </Field>
        {error && <Alert tone="bad">{error}</Alert>}
      </form>
    </Modal>
  );
}

function ShareModal({
  open,
  onClose,
  onSaved,
  entities,
  taxpayers,
  outside,
  totals,
}: {
  open: boolean;
  onClose: () => void;
  onSaved: () => Promise<void>;
  entities: Entity[];
  taxpayers: Taxpayer[];
  outside: OutsideOwner[];
  totals: Record<string, number>;
}) {
  const { base } = usePlan();
  const [f, setF] = useState({
    owned_entity_id: "",
    owner: "",
    profit_pct: "",
    material_participation: true,
    limited_partner: false,
  });
  const { saving, error, save } = useSave(onSaved, onClose);
  const entityId = f.owned_entity_id || entities[0]?.id || "";
  const remaining = useMemo(
    () => Math.max(0, 100 - (totals[entityId] ?? 0)),
    [totals, entityId],
  );
  return (
    <Modal
      open={open}
      onOpenChange={(o) => !o && onClose()}
      title="Add ownership share"
      footer={
        <ModalFooter
          form="f-share"
          saving={saving}
          onClose={onClose}
          label="Add share"
        />
      }
    >
      <form
        id="f-share"
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          void save(
            () =>
              post(`${base}/ownership`, {
                owned_entity_id: entityId,
                ...ownerBody(f.owner || `t:${taxpayers[0]?.id ?? ""}`),
                profit_pct: f.profit_pct || String(remaining),
                material_participation: f.material_participation,
                limited_partner: f.limited_partner,
              }),
            "Share added.",
          );
        }}
      >
        <Field label="Entity" htmlFor="se">
          <Select
            id="se"
            value={entityId}
            onChange={(e) => setF({ ...f, owned_entity_id: e.target.value })}
          >
            {entities.map((x) => (
              <option key={x.id} value={x.id}>
                {x.legal_name}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Owner" htmlFor="so">
          <Select
            id="so"
            value={f.owner || `t:${taxpayers[0]?.id ?? ""}`}
            onChange={(e) => setF({ ...f, owner: e.target.value })}
          >
            <optgroup label="People">
              {taxpayers.map((x) => (
                <option key={x.id} value={`t:${x.id}`}>
                  {x.display_name}
                </option>
              ))}
            </optgroup>
            <optgroup label="Entities">
              {entities
                .filter((x) => x.id !== entityId)
                .map((x) => (
                  <option key={x.id} value={`e:${x.id}`}>
                    {x.legal_name}
                  </option>
                ))}
            </optgroup>
            {outside.length > 0 && (
              <optgroup label="Outside owners (not modeled)">
                {outside.map((x) => (
                  <option key={x.id} value={`o:${x.id}`}>
                    {x.name}
                  </option>
                ))}
              </optgroup>
            )}
          </Select>
        </Field>
        <Field
          label="Profit share (%)"
          htmlFor="sp"
          hint={`${pct(remaining)} is unassigned for this entity.`}
        >
          <Input
            id="sp"
            inputMode="decimal"
            placeholder={String(remaining)}
            value={f.profit_pct}
            onChange={(e) => setF({ ...f, profit_pct: e.target.value })}
          />
        </Field>
        <label className="flex items-start gap-2 text-sm text-slate-700">
          <input
            type="checkbox"
            className="mt-0.5"
            checked={f.material_participation}
            onChange={(e) =>
              setF({ ...f, material_participation: e.target.checked })
            }
          />
          <span>
            Materially participates (otherwise passive, Sec. 469)
          </span>
        </label>
        <label className="flex items-start gap-2 text-sm text-slate-700">
          <input
            type="checkbox"
            className="mt-0.5"
            checked={f.limited_partner}
            onChange={(e) => setF({ ...f, limited_partner: e.target.checked })}
          />
          <span>
            Limited partner (partnerships: no SE tax on the share, Sec.
            1402(a)(13))
          </span>
        </label>
        {error && <Alert tone="bad">{error}</Alert>}
      </form>
    </Modal>
  );
}

function ownerBody(v: string): Record<string, string> {
  const [kind, id = ""] = v.split(":");
  if (kind === "e") return { owner_entity_id: id };
  if (kind === "o") return { owner_outside_id: id };
  return { owner_taxpayer_id: id };
}

export default function SetupPage() {
  return (
    <Suspense>
      <Setup />
    </Suspense>
  );
}
