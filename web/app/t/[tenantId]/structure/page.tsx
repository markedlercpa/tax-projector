"use client";

import {
  Background,
  Controls,
  applyNodeChanges,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Connection,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Building2, LayoutGrid, Trash2, User } from "lucide-react";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import ClientHeader from "@/components/client/ClientHeader";
import ConfirmDialog, { type ConfirmRequest } from "@/components/ConfirmDialog";
import { Alert, Badge, Button, Card, Field, Input, Modal, Select, Spinner, cx } from "@/components/ui";
import { del, get, patch, post, put } from "@/lib/api";
import { BOOKS_SOURCES, FILING_STATUS, RETURN_FORMS, STATES, friendly, pct } from "@/lib/format";
import type { Entity, Ownership, Structure, Taxpayer, Workspace } from "@/lib/types";

/* ---------- Layout ---------- */

const COL = 250;
const ROW = 170;

/** Owners on top, owned entities below: each entity sits one row under its deepest owner. */
function autoLayout(s: Structure): Record<string, { x: number; y: number }> {
  const owners = new Map<string, string[]>();
  for (const o of s.ownership) owners.set(o.owned_entity_id, [...(owners.get(o.owned_entity_id) ?? []), o.owner_id]);
  const rank = new Map<string, number>();
  for (const t of s.taxpayers) rank.set(t.id, 0);
  const visiting = new Set<string>();
  const depth = (id: string): number => {
    if (rank.has(id)) return rank.get(id)!;
    if (visiting.has(id)) return 1; // a loop; the API rejects these, so this is a guard only
    visiting.add(id);
    const up = owners.get(id) ?? [];
    const r = up.length ? Math.max(...up.map(depth)) + 1 : 1;
    visiting.delete(id);
    rank.set(id, r);
    return r;
  };
  for (const e of s.entities) depth(e.id);
  const rows = new Map<number, string[]>();
  for (const [id, r] of rank) rows.set(r, [...(rows.get(r) ?? []), id]);
  const out: Record<string, { x: number; y: number }> = {};
  for (const [r, ids] of rows) {
    ids.forEach((id, i) => {
      out[id] = { x: (i - (ids.length - 1) / 2) * COL, y: r * ROW };
    });
  }
  return out;
}

/* ---------- Nodes ---------- */

type EntityData = { entity: Entity; owned: number; issue: "error" | "warning" | null };
type PersonData = { person: Taxpayer };

function EntityNode({ data, selected }: NodeProps<Node<EntityData>>) {
  const e = data.entity;
  const form = RETURN_FORMS.find((r) => r.value === e.return_form)?.short ?? e.return_form;
  return (
    <div
      className={cx(
        "w-[200px] rounded-lg border bg-white px-3 py-2 shadow-card",
        selected ? "border-brand-500 ring-2 ring-brand-200" : data.issue === "error" ? "border-rose-300" : "border-slate-300",
      )}
    >
      <Handle type="target" position={Position.Top} className="!h-2.5 !w-2.5 !bg-slate-400" />
      <div className="flex items-start gap-2">
        <Building2 className="mt-0.5 h-4 w-4 shrink-0 text-brand-600" aria-hidden />
        <div className="min-w-0">
          <p className="truncate text-sm font-medium" title={e.legal_name}>
            {e.legal_name}
          </p>
          <div className="mt-1 flex flex-wrap gap-1">
            <Badge tone="brand">{form}</Badge>
            {e.state && <Badge>{e.state}</Badge>}
            <Badge tone={data.owned === 100 ? "good" : "warn"}>{pct(data.owned)} owned</Badge>
          </div>
        </div>
      </div>
      <Handle type="source" position={Position.Bottom} className="!h-2.5 !w-2.5 !bg-brand-500" />
    </div>
  );
}

function PersonNode({ data, selected }: NodeProps<Node<PersonData>>) {
  const p = data.person;
  return (
    <div
      className={cx(
        "w-[180px] rounded-full border bg-emerald-50 px-4 py-2 shadow-card",
        selected ? "border-brand-500 ring-2 ring-brand-200" : "border-emerald-300",
      )}
    >
      <div className="flex items-center gap-2">
        <User className="h-4 w-4 shrink-0 text-emerald-700" aria-hidden />
        <div className="min-w-0">
          <p className="truncate text-sm font-medium" title={p.display_name}>
            {p.display_name}
          </p>
          <p className="text-xs text-slate-500">
            {p.filing_status.toUpperCase()}
            {p.state ? `, ${p.state}` : ""}
          </p>
        </div>
      </div>
      <Handle type="source" position={Position.Bottom} className="!h-2.5 !w-2.5 !bg-emerald-600" />
    </div>
  );
}

const nodeTypes = { entity: EntityNode, person: PersonNode };

/* ---------- Page ---------- */

type Draft =
  | { kind: "entity"; editing: Entity | null; x: number; y: number }
  | { kind: "person"; editing: Taxpayer | null; x: number; y: number };
type ShareDraft = { owner_id: string; owner_kind: "taxpayer" | "entity"; owned_entity_id: string; editing: Ownership | null };

function Designer() {
  const { tenantId } = useParams<{ tenantId: string }>();
  const base = `/t/${tenantId}`;
  const flow = useReactFlow();
  const [ws, setWs] = useState<Workspace | null>(null);
  const [s, setS] = useState<Structure | null>(null);
  const [error, setError] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [share, setShare] = useState<ShareDraft | null>(null);
  const [confirmReq, setConfirmReq] = useState<ConfirmRequest | null>(null);
  const canEdit = Boolean(ws?.can.create_workspace);

  const load = useCallback(async () => {
    try {
      const [w, st] = await Promise.all([get<Workspace>(base), get<Structure>(`${base}/structure`)]);
      setWs(w);
      setS(st);
    } catch (e) {
      setError(friendly(e));
    }
  }, [base]);
  useEffect(() => {
    void load();
  }, [load]);

  const names = useMemo(() => {
    const m = new Map<string, string>();
    s?.entities.forEach((e) => m.set(e.id, e.legal_name));
    s?.taxpayers.forEach((t) => m.set(t.id, t.display_name));
    return m;
  }, [s]);

  const [nodes, setNodes] = useState<Node[]>([]);
  useEffect(() => {
    if (!s) return;
    const auto = autoLayout(s);
    const owned = new Map<string, number>();
    for (const o of s.ownership) owned.set(o.owned_entity_id, (owned.get(o.owned_entity_id) ?? 0) + Number(o.profit_pct));
    const issue = new Map<string, "error" | "warning">();
    for (const i of s.issues) if (i.entity_id && issue.get(i.entity_id) !== "error") issue.set(i.entity_id, i.level);
    setNodes([
      ...s.taxpayers.map((t) => ({
        id: t.id,
        type: "person",
        position: t.diagram_x != null && t.diagram_y != null ? { x: t.diagram_x, y: t.diagram_y } : auto[t.id]!,
        data: { person: t },
      })),
      ...s.entities.map((e) => ({
        id: e.id,
        type: "entity",
        position: e.diagram_x != null && e.diagram_y != null ? { x: e.diagram_x, y: e.diagram_y } : auto[e.id]!,
        data: { entity: e, owned: owned.get(e.id) ?? 0, issue: issue.get(e.id) ?? null },
      })),
    ]);
  }, [s]);

  const edges: Edge[] = useMemo(
    () =>
      (s?.ownership ?? []).map((o) => ({
        id: o.id,
        source: o.owner_id,
        target: o.owned_entity_id,
        label: `${pct(o.profit_pct)}${o.limited_partner ? " LP" : ""}${o.material_participation ? "" : " passive"}`,
        labelBgPadding: [6, 3] as [number, number],
        labelBgBorderRadius: 4,
        labelStyle: { fontSize: 12, fontWeight: 600 },
        markerEnd: { type: MarkerType.ArrowClosed },
        style: { strokeWidth: 1.5, strokeDasharray: o.material_participation ? undefined : "5 4" },
        data: { ownership: o },
      })),
    [s],
  );

  async function savePositions(list: { id: string; x: number; y: number }[]) {
    if (!s || !canEdit || list.length === 0) return;
    const kinds = new Set(s.entities.map((e) => e.id));
    try {
      await put(`${base}/structure/positions`, {
        nodes: list.map((n) => ({ kind: kinds.has(n.id) ? "entity" : "taxpayer", id: n.id, x: n.x, y: n.y })),
      });
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  async function tidy() {
    if (!s) return;
    const auto = autoLayout(s);
    setNodes((ns) => ns.map((n) => ({ ...n, position: auto[n.id] ?? n.position })));
    await savePositions(Object.entries(auto).map(([id, p]) => ({ id, ...p })));
    setTimeout(() => void flow.fitView({ padding: 0.2 }), 50);
  }

  function onConnect(c: Connection) {
    if (!s || !c.source || !c.target) return;
    if (!s.entities.some((e) => e.id === c.target)) {
      toast.error("Connect an owner to an entity. People cannot be owned.");
      return;
    }
    const kind = s.taxpayers.some((t) => t.id === c.source) ? "taxpayer" : "entity";
    setShare({ owner_id: c.source, owner_kind: kind, owned_entity_id: c.target, editing: null });
  }

  function onDrop(ev: React.DragEvent) {
    ev.preventDefault();
    const kind = ev.dataTransfer.getData("application/ez-node");
    if (kind !== "entity" && kind !== "person") return;
    const p = flow.screenToFlowPosition({ x: ev.clientX, y: ev.clientY });
    setDraft({ kind, editing: null, x: Math.round(p.x), y: Math.round(p.y) } as Draft);
  }

  if (error) return <Alert tone="bad">{error}</Alert>;
  if (!s) return <Spinner />;
  const errors = s.issues.filter((i) => i.level === "error");
  const warnings = s.issues.filter((i) => i.level === "warning");

  return (
    <div className="grid gap-4 lg:grid-cols-[220px_minmax(0,1fr)_300px]">
      <Card title="Add" description={canEdit ? "Drag onto the canvas" : "View only for your role"}>
        <div className="space-y-2">
          {(
            [
              ["entity", "Entity", Building2, "S corp, partnership, C corp, Schedule C or disregarded LLC"],
              ["person", "Person", User, "An individual or couple filing a 1040"],
            ] as const
          ).map(([kind, label, Icon, help]) => (
            <div
              key={kind}
              draggable={canEdit}
              onDragStart={(ev) => {
                ev.dataTransfer.setData("application/ez-node", kind);
                ev.dataTransfer.effectAllowed = "move";
              }}
              onClick={() => canEdit && setDraft({ kind, editing: null, x: 0, y: 0 } as Draft)}
              className={cx(
                "flex items-start gap-2 rounded-md border border-slate-200 bg-white p-2.5",
                canEdit ? "cursor-grab hover:border-brand-300 hover:bg-brand-50" : "opacity-50",
              )}
            >
              <Icon className="mt-0.5 h-4 w-4 text-slate-500" aria-hidden />
              <div>
                <p className="text-sm font-medium">{label}</p>
                <p className="text-xs text-slate-500">{help}</p>
              </div>
            </div>
          ))}
        </div>
        <div className="mt-4 space-y-1.5 text-xs text-slate-500">
          <p>Drag from an owner&apos;s bottom dot to an entity to add a share.</p>
          <p>Click a line to change the percent or remove it. Click a box to edit it.</p>
          <p>Dashed lines are passive owners.</p>
        </div>
      </Card>

      <div
        className="h-[calc(100vh-15rem)] min-h-[520px] overflow-hidden rounded-lg border border-slate-200 bg-white"
        onDragOver={(ev) => {
          ev.preventDefault();
          ev.dataTransfer.dropEffect = "move";
        }}
        onDrop={onDrop}
      >
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          onNodesChange={(changes) => setNodes((ns) => applyNodeChanges(changes, ns))}
          onNodeDragStop={(_, __, moved) =>
            void savePositions(moved.map((n) => ({ id: n.id, x: Math.round(n.position.x), y: Math.round(n.position.y) })))
          }
          onConnect={onConnect}
          onEdgeClick={(_, e) => {
            const o = (e.data as { ownership: Ownership }).ownership;
            if (canEdit) setShare({ owner_id: o.owner_id, owner_kind: o.owner_kind, owned_entity_id: o.owned_entity_id, editing: o });
          }}
          onNodeClick={(_, n) => {
            if (!canEdit) return;
            if (n.type === "entity") setDraft({ kind: "entity", editing: (n.data as EntityData).entity, x: 0, y: 0 });
            else setDraft({ kind: "person", editing: (n.data as PersonData).person, x: 0, y: 0 });
          }}
          nodesDraggable={canEdit}
          nodesConnectable={canEdit}
          deleteKeyCode={null}
          fitView
          fitViewOptions={{ padding: 0.2 }}
          proOptions={{ hideAttribution: true }}
        >
          <Background gap={20} color="#e2e8f0" />
          <Controls showInteractive={false} />
          <MiniMap pannable zoomable className="!hidden md:!block" />
        </ReactFlow>
      </div>

      <div className="space-y-4">
        <Card
          title="Checks"
          actions={
            canEdit && (
              <Button size="sm" variant="secondary" icon={<LayoutGrid className="h-4 w-4" />} onClick={() => void tidy()}>
                Tidy layout
              </Button>
            )
          }
        >
          {s.issues.length === 0 ? (
            <p className="text-sm text-emerald-700">Every entity is owned 100% and the structure has no loops.</p>
          ) : (
            <ul className="space-y-2 text-sm">
              {[...errors, ...warnings].map((i) => (
                <li key={i.message} className="flex gap-2">
                  <Badge tone={i.level === "error" ? "bad" : "warn"}>{i.level === "error" ? "Fix" : "Check"}</Badge>
                  <span className="text-slate-700">{i.message}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Ownership" padded={false}>
          {s.ownership.length === 0 ? (
            <p className="px-5 py-4 text-sm text-slate-500">No shares yet.</p>
          ) : (
            <table className="table-base">
              <tbody>
                {s.ownership.map((o) => (
                  <tr
                    key={o.id}
                    className={canEdit ? "cursor-pointer hover:bg-slate-50" : ""}
                    onClick={() =>
                      canEdit && setShare({ owner_id: o.owner_id, owner_kind: o.owner_kind, owned_entity_id: o.owned_entity_id, editing: o })
                    }
                  >
                    <td className="text-xs">
                      <span className="font-medium">{names.get(o.owner_id)}</span>
                      <span className="text-slate-400"> owns </span>
                      <span className="font-medium">{names.get(o.owned_entity_id)}</span>
                    </td>
                    <td className="num text-xs">{pct(o.profit_pct)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      </div>

      {draft?.kind === "entity" && (
        <EntityEditor
          base={base}
          draft={draft}
          onClose={() => setDraft(null)}
          onSaved={load}
          onDelete={(e) =>
            setConfirmReq({
              title: `Delete ${e.legal_name}?`,
              body: "This removes the entity, its ownership lines, its books and its projections in every plan. This can't be undone.",
              typeToConfirm: e.legal_name,
              confirmLabel: "Delete entity",
              run: async () => {
                await del(`${base}/entities/${e.id}`);
                setDraft(null);
                await load();
              },
            })
          }
        />
      )}
      {draft?.kind === "person" && (
        <PersonEditor
          base={base}
          draft={draft}
          onClose={() => setDraft(null)}
          onSaved={load}
          onDelete={(t) =>
            setConfirmReq({
              title: `Delete ${t.display_name}?`,
              body: "This removes the person, their ownership lines and their wages and planning inputs. This can't be undone.",
              typeToConfirm: t.display_name,
              confirmLabel: "Delete person",
              run: async () => {
                await del(`${base}/taxpayers/${t.id}`);
                setDraft(null);
                await load();
              },
            })
          }
        />
      )}
      {share && (
        <ShareEditor
          base={base}
          draft={share}
          names={names}
          ownedForm={s.entities.find((e) => e.id === share.owned_entity_id)?.return_form ?? ""}
          onClose={() => setShare(null)}
          onSaved={load}
        />
      )}
      <ConfirmDialog request={confirmReq} onClose={() => setConfirmReq(null)} />
    </div>
  );
}

/* ---------- Editors ---------- */

function useSaver(onSaved: () => Promise<void>, onClose: () => void) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  async function save(fn: () => Promise<unknown>, ok: string) {
    setSaving(true);
    setError("");
    try {
      await fn();
      toast.success(ok);
      await onSaved();
      onClose();
    } catch (e) {
      setError(friendly(e));
    } finally {
      setSaving(false);
    }
  }
  return { saving, error, save };
}

function Footer({ form, saving, onClose, label, onDelete }: { form: string; saving: boolean; onClose: () => void; label: string; onDelete?: () => void }) {
  return (
    <>
      {onDelete && (
        <Button variant="danger" className="mr-auto" icon={<Trash2 className="h-4 w-4" />} onClick={onDelete}>
          Delete
        </Button>
      )}
      <Button variant="secondary" onClick={onClose}>
        Cancel
      </Button>
      <Button type="submit" form={form} loading={saving}>
        {label}
      </Button>
    </>
  );
}

function EntityEditor({
  base,
  draft,
  onClose,
  onSaved,
  onDelete,
}: {
  base: string;
  draft: Extract<Draft, { kind: "entity" }>;
  onClose: () => void;
  onSaved: () => Promise<void>;
  onDelete: (e: Entity) => void;
}) {
  const e = draft.editing;
  const [f, setF] = useState({
    legal_name: e?.legal_name ?? "",
    return_form: e?.return_form ?? "1120-S",
    books_source: e?.books_source ?? "manual",
    fye_month: e?.fye_month ?? 12,
    state: e?.state ?? "",
    sstb: e?.sstb ?? false,
    ptet_elected: e?.ptet_elected ?? false,
  });
  const { saving, error, save } = useSaver(onSaved, onClose);
  return (
    <Modal
      open
      onOpenChange={(o) => !o && onClose()}
      title={e ? `Edit ${e.legal_name}` : "Add entity"}
      description="Disregarded entities fold into their single owner. Schedule C is a sole proprietorship owned by one person."
      footer={<Footer form="f-se" saving={saving} onClose={onClose} label={e ? "Save" : "Add entity"} onDelete={e ? () => onDelete(e) : undefined} />}
    >
      <form
        id="f-se"
        className="space-y-4"
        onSubmit={(ev) => {
          ev.preventDefault();
          void save(
            () =>
              e
                ? patch(`${base}/entities/${e.id}`, {
                    legal_name: f.legal_name,
                    return_form: f.return_form,
                    books_source: f.books_source,
                    state: f.state,
                    sstb: f.sstb,
                    ptet_elected: f.ptet_elected,
                  })
                : post(`${base}/entities`, { ...f, diagram_x: draft.x, diagram_y: draft.y }),
            e ? "Entity updated." : "Entity added.",
          );
        }}
      >
        <Field label="Legal name" htmlFor="sen">
          <Input id="sen" autoFocus required value={f.legal_name} onChange={(x) => setF({ ...f, legal_name: x.target.value })} />
        </Field>
        <Field label="Return" htmlFor="ser">
          <Select id="ser" value={f.return_form} onChange={(x) => setF({ ...f, return_form: x.target.value })}>
            {RETURN_FORMS.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}
              </option>
            ))}
          </Select>
        </Field>
        <div className="grid grid-cols-2 gap-4">
          <Field label="State" htmlFor="ses">
            <Select id="ses" value={f.state} onChange={(x) => setF({ ...f, state: x.target.value })}>
              {STATES.map((x) => (
                <option key={x.value} value={x.value}>
                  {x.label}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Books from" htmlFor="seb">
            <Select id="seb" value={f.books_source} onChange={(x) => setF({ ...f, books_source: x.target.value })}>
              {BOOKS_SOURCES.map((b) => (
                <option key={b.value} value={b.value}>
                  {b.short}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <label className="flex items-start gap-2 text-sm text-slate-700">
          <input type="checkbox" className="mt-0.5" checked={f.sstb} onChange={(x) => setF({ ...f, sstb: x.target.checked })} />
          <span>Specified service trade or business, Sec. 199A(d)(2)</span>
        </label>
        {(f.state === "MD" || f.state === "VA") && (f.return_form === "1120-S" || f.return_form === "1065") && (
          <label className="flex items-start gap-2 text-sm text-slate-700">
            <input type="checkbox" className="mt-0.5" checked={f.ptet_elected} onChange={(x) => setF({ ...f, ptet_elected: x.target.checked })} />
            <span>Pass-through entity tax elected for this year</span>
          </label>
        )}
        {error && <Alert tone="bad">{error}</Alert>}
      </form>
    </Modal>
  );
}

function PersonEditor({
  base,
  draft,
  onClose,
  onSaved,
  onDelete,
}: {
  base: string;
  draft: Extract<Draft, { kind: "person" }>;
  onClose: () => void;
  onSaved: () => Promise<void>;
  onDelete: (t: Taxpayer) => void;
}) {
  const t = draft.editing;
  const [f, setF] = useState({
    display_name: t?.display_name ?? "",
    filing_status: t?.filing_status ?? "mfj",
    state: t?.state ?? "",
  });
  const { saving, error, save } = useSaver(onSaved, onClose);
  return (
    <Modal
      open
      onOpenChange={(o) => !o && onClose()}
      title={t ? `Edit ${t.display_name}` : "Add person"}
      description="Use the name as it appears on the 1040."
      footer={<Footer form="f-sp" saving={saving} onClose={onClose} label={t ? "Save" : "Add person"} onDelete={t ? () => onDelete(t) : undefined} />}
    >
      <form
        id="f-sp"
        className="space-y-4"
        onSubmit={(ev) => {
          ev.preventDefault();
          const body = { ...f, type: f.filing_status === "mfj" ? "couple" : "individual" };
          void save(
            () => (t ? patch(`${base}/taxpayers/${t.id}`, body) : post(`${base}/taxpayers`, { ...body, diagram_x: draft.x, diagram_y: draft.y })),
            t ? "Person updated." : "Person added.",
          );
        }}
      >
        <Field label="Name" htmlFor="spn">
          <Input id="spn" autoFocus required value={f.display_name} onChange={(x) => setF({ ...f, display_name: x.target.value })} />
        </Field>
        <div className="grid grid-cols-2 gap-4">
          <Field label="Filing status" htmlFor="spf">
            <Select id="spf" value={f.filing_status} onChange={(x) => setF({ ...f, filing_status: x.target.value })}>
              {Object.entries(FILING_STATUS).map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="State of residence" htmlFor="sps">
            <Select id="sps" value={f.state} onChange={(x) => setF({ ...f, state: x.target.value })}>
              {STATES.map((x) => (
                <option key={x.value} value={x.value}>
                  {x.label}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        {error && <Alert tone="bad">{error}</Alert>}
      </form>
    </Modal>
  );
}

function ShareEditor({
  base,
  draft,
  names,
  ownedForm,
  onClose,
  onSaved,
}: {
  base: string;
  draft: ShareDraft;
  names: Map<string, string>;
  ownedForm: string;
  onClose: () => void;
  onSaved: () => Promise<void>;
}) {
  const o = draft.editing;
  const [f, setF] = useState({
    profit_pct: o ? String(Number(o.profit_pct)) : "",
    material_participation: o?.material_participation ?? true,
    limited_partner: o?.limited_partner ?? false,
  });
  const { saving, error, save } = useSaver(onSaved, onClose);
  return (
    <Modal
      open
      onOpenChange={(x) => !x && onClose()}
      title={o ? "Edit ownership" : "Add ownership"}
      description={`${names.get(draft.owner_id) ?? "Owner"} owns ${names.get(draft.owned_entity_id) ?? "entity"}`}
      footer={
        <Footer
          form="f-sh"
          saving={saving}
          onClose={onClose}
          label={o ? "Save" : "Add share"}
          onDelete={o ? () => void save(() => del(`${base}/ownership/${o.id}`), "Share removed.") : undefined}
        />
      }
    >
      <form
        id="f-sh"
        className="space-y-4"
        onSubmit={(ev) => {
          ev.preventDefault();
          void save(
            () =>
              o
                ? patch(`${base}/ownership/${o.id}`, f)
                : post(`${base}/ownership`, {
                    ...f,
                    owned_entity_id: draft.owned_entity_id,
                    ...(draft.owner_kind === "taxpayer" ? { owner_taxpayer_id: draft.owner_id } : { owner_entity_id: draft.owner_id }),
                  }),
            o ? "Share updated." : "Share added.",
          );
        }}
      >
        <Field label="Profit share (%)" htmlFor="shp">
          <Input id="shp" autoFocus required inputMode="decimal" value={f.profit_pct} onChange={(x) => setF({ ...f, profit_pct: x.target.value })} />
        </Field>
        {draft.owner_kind === "taxpayer" && (
          <label className="flex items-start gap-2 text-sm text-slate-700">
            <input
              type="checkbox"
              className="mt-0.5"
              checked={f.material_participation}
              onChange={(x) => setF({ ...f, material_participation: x.target.checked })}
            />
            <span>Materially participates (otherwise passive, Sec. 469)</span>
          </label>
        )}
        {ownedForm === "1065" && (
          <label className="flex items-start gap-2 text-sm text-slate-700">
            <input type="checkbox" className="mt-0.5" checked={f.limited_partner} onChange={(x) => setF({ ...f, limited_partner: x.target.checked })} />
            <span>Limited partner: no SE tax except guaranteed payments, Sec. 1402(a)(13)</span>
          </label>
        )}
        {error && <Alert tone="bad">{error}</Alert>}
      </form>
    </Modal>
  );
}

export default function StructurePage() {
  const { tenantId } = useParams<{ tenantId: string }>();
  const [name, setName] = useState<string>();
  useEffect(() => {
    get<Workspace>(`/t/${tenantId}`)
      .then((w) => setName(w.name))
      .catch(() => undefined);
  }, [tenantId]);
  return (
    <>
      <ClientHeader tenantId={tenantId} name={name} />
      <main className="mx-auto max-w-[1440px] px-4 py-6 sm:px-6">
        <div className="mb-4">
          <h2 className="text-lg font-semibold">Entity structure</h2>
          <p className="text-sm text-slate-500">
            People and entities shared by every plan for this client. Arrows point from owner to owned entity; income flows back up to the owners, tier by tier.
          </p>
        </div>
        <ReactFlowProvider>
          <Designer />
        </ReactFlowProvider>
      </main>
    </>
  );
}
