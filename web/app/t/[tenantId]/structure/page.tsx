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
import {
  Briefcase,
  Building2,
  LayoutGrid,
  PieChart,
  Trash2,
  User,
} from "lucide-react";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import ClientHeader from "@/components/client/ClientHeader";
import ConfirmDialog, { type ConfirmRequest } from "@/components/ConfirmDialog";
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
import {
  BOOKS_SOURCES,
  FILING_STATUS,
  RETURN_FORMS,
  STATES,
  friendly,
  pct,
} from "@/lib/format";
import type {
  Entity,
  OutsideOwner,
  OutsideType,
  Ownership,
  Structure,
  Taxpayer,
  Workspace,
} from "@/lib/types";

/* ---------- Layout ---------- */

const COL = 250;
const ROW = 170;

/** Owners on top, owned entities below: each entity sits one row under its deepest owner. */
function autoLayout(s: Structure): Record<string, { x: number; y: number }> {
  const owners = new Map<string, string[]>();
  for (const o of s.ownership)
    owners.set(o.owned_entity_id, [
      ...(owners.get(o.owned_entity_id) ?? []),
      o.owner_id,
    ]);
  const rank = new Map<string, number>();
  for (const t of s.taxpayers) rank.set(t.id, 0);
  for (const x of s.outside_owners) rank.set(x.id, 0);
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

type EntityData = {
  entity: Entity;
  owned: number;
  issue: "error" | "warning" | null;
};
type PersonData = { person: Taxpayer };

function EntityNode({ data, selected }: NodeProps<Node<EntityData>>) {
  const e = data.entity;
  const form =
    RETURN_FORMS.find((r) => r.value === e.return_form)?.short ?? e.return_form;
  return (
    <div
      className={cx(
        "w-[200px] rounded-lg border bg-white px-3 py-2 shadow-card",
        selected
          ? "border-brand-500 ring-2 ring-brand-200"
          : data.issue === "error"
            ? "border-rose-300"
            : "border-slate-300",
      )}
    >
      <Handle
        type="target"
        position={Position.Top}
        className="!h-2.5 !w-2.5 !bg-slate-400"
      />
      <div className="flex items-start gap-2">
        <Building2
          className="mt-0.5 h-4 w-4 shrink-0 text-brand-600"
          aria-hidden
        />
        <div className="min-w-0">
          <p className="truncate text-sm font-medium" title={e.legal_name}>
            {e.legal_name}
          </p>
          <div className="mt-1 flex flex-wrap gap-1">
            <Badge tone="brand">{form}</Badge>
            {e.state && <Badge>{e.state}</Badge>}
            <Badge tone={data.owned === 100 ? "good" : "warn"}>
              {pct(data.owned)} owned
            </Badge>
          </div>
        </div>
      </div>
      <Handle
        type="source"
        position={Position.Bottom}
        className="!h-2.5 !w-2.5 !bg-brand-500"
      />
    </div>
  );
}

function PersonNode({ data, selected }: NodeProps<Node<PersonData>>) {
  const p = data.person;
  return (
    <div
      className={cx(
        "w-[180px] rounded-full border bg-emerald-50 px-4 py-2 shadow-card",
        selected
          ? "border-brand-500 ring-2 ring-brand-200"
          : "border-emerald-300",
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
      <Handle
        type="source"
        position={Position.Bottom}
        className="!h-2.5 !w-2.5 !bg-emerald-600"
      />
    </div>
  );
}

const OUTSIDE_TYPES: { value: OutsideType; label: string }[] = [
  { value: "corporation", label: "Corporation" },
  { value: "individual", label: "Individual" },
  { value: "partnership", label: "Partnership or LLC" },
  { value: "trust", label: "Trust or estate" },
  { value: "tax_exempt", label: "Tax-exempt organization" },
  { value: "foreign", label: "Foreign person or entity" },
  { value: "other", label: "Other or mixed" },
];
const outsideLabel = (t: string) =>
  OUTSIDE_TYPES.find((x) => x.value === t)?.label ?? t;

type OutsideData = { outside: OutsideOwner };

function OutsideNode({ data, selected }: NodeProps<Node<OutsideData>>) {
  const x = data.outside;
  return (
    <div
      className={cx(
        "w-[190px] rounded-lg border-2 border-dashed bg-slate-50 px-3 py-2",
        selected
          ? "border-brand-500 ring-2 ring-brand-200"
          : "border-slate-300",
      )}
    >
      <div className="flex items-start gap-2">
        <Briefcase
          className="mt-0.5 h-4 w-4 shrink-0 text-slate-500"
          aria-hidden
        />
        <div className="min-w-0">
          <p
            className="truncate text-sm font-medium text-slate-700"
            title={x.name}
          >
            {x.name}
          </p>
          <p className="text-xs text-slate-500">{outsideLabel(x.owner_type)}</p>
          <p className="mt-0.5 text-[11px] font-medium uppercase tracking-wide text-slate-400">
            Outside, not modeled
          </p>
        </div>
      </div>
      <Handle
        type="source"
        position={Position.Bottom}
        className="!h-2.5 !w-2.5 !bg-slate-500"
      />
    </div>
  );
}

const nodeTypes = {
  entity: EntityNode,
  person: PersonNode,
  outside: OutsideNode,
};

/* ---------- Page ---------- */

type Draft =
  | { kind: "entity"; editing: Entity | null; x: number; y: number }
  | { kind: "person"; editing: Taxpayer | null; x: number; y: number }
  | { kind: "outside"; editing: OutsideOwner | null; x: number; y: number };
type ShareDraft = {
  owner_id: string;
  owner_kind: Ownership["owner_kind"];
  owned_entity_id: string;
  editing: Ownership | null;
};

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
      const [w, st] = await Promise.all([
        get<Workspace>(base),
        get<Structure>(`${base}/structure`),
      ]);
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
    s?.outside_owners.forEach((x) => m.set(x.id, x.name));
    return m;
  }, [s]);

  const [nodes, setNodes] = useState<Node[]>([]);
  useEffect(() => {
    if (!s) return;
    const auto = autoLayout(s);
    const owned = new Map<string, number>();
    for (const o of s.ownership)
      owned.set(
        o.owned_entity_id,
        (owned.get(o.owned_entity_id) ?? 0) + Number(o.profit_pct),
      );
    const issue = new Map<string, "error" | "warning">();
    for (const i of s.issues)
      if (i.entity_id && issue.get(i.entity_id) !== "error")
        issue.set(i.entity_id, i.level);
    setNodes([
      ...s.taxpayers.map((t) => ({
        id: t.id,
        type: "person",
        position:
          t.diagram_x != null && t.diagram_y != null
            ? { x: t.diagram_x, y: t.diagram_y }
            : auto[t.id]!,
        data: { person: t },
      })),
      ...s.outside_owners.map((x) => ({
        id: x.id,
        type: "outside",
        position:
          x.diagram_x != null && x.diagram_y != null
            ? { x: x.diagram_x, y: x.diagram_y }
            : auto[x.id]!,
        data: { outside: x },
      })),
      ...s.entities.map((e) => ({
        id: e.id,
        type: "entity",
        position:
          e.diagram_x != null && e.diagram_y != null
            ? { x: e.diagram_x, y: e.diagram_y }
            : auto[e.id]!,
        data: {
          entity: e,
          owned: owned.get(e.id) ?? 0,
          issue: issue.get(e.id) ?? null,
        },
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
        style: {
          strokeWidth: 1.5,
          strokeDasharray: o.material_participation ? undefined : "5 4",
        },
        data: { ownership: o },
      })),
    [s],
  );

  async function savePositions(list: { id: string; x: number; y: number }[]) {
    if (!s || !canEdit || list.length === 0) return;
    const ents = new Set(s.entities.map((e) => e.id));
    const outs = new Set(s.outside_owners.map((x) => x.id));
    const kindOf = (id: string) =>
      ents.has(id) ? "entity" : outs.has(id) ? "outside" : "taxpayer";
    try {
      await put(`${base}/structure/positions`, {
        nodes: list.map((n) => ({
          kind: kindOf(n.id),
          id: n.id,
          x: n.x,
          y: n.y,
        })),
      });
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  async function tidy() {
    if (!s) return;
    const auto = autoLayout(s);
    setNodes((ns) =>
      ns.map((n) => ({ ...n, position: auto[n.id] ?? n.position })),
    );
    await savePositions(Object.entries(auto).map(([id, p]) => ({ id, ...p })));
    setTimeout(() => void flow.fitView({ padding: 0.2 }), 50);
  }

  function onConnect(c: Connection) {
    if (!s || !c.source || !c.target) return;
    if (!s.entities.some((e) => e.id === c.target)) {
      toast.error(
        "Connect an owner to an entity. People and outside owners cannot be owned.",
      );
      return;
    }
    const kind = s.taxpayers.some((t) => t.id === c.source)
      ? "taxpayer"
      : s.outside_owners.some((x) => x.id === c.source)
        ? "outside"
        : "entity";
    setShare({
      owner_id: c.source,
      owner_kind: kind,
      owned_entity_id: c.target,
      editing: null,
    });
  }

  function onDrop(ev: React.DragEvent) {
    ev.preventDefault();
    const kind = ev.dataTransfer.getData("application/ez-node");
    if (kind !== "entity" && kind !== "person" && kind !== "outside") return;
    const p = flow.screenToFlowPosition({ x: ev.clientX, y: ev.clientY });
    setDraft({
      kind,
      editing: null,
      x: Math.round(p.x),
      y: Math.round(p.y),
    } as Draft);
  }

  if (error) return <Alert tone="bad">{error}</Alert>;
  if (!s) return <Spinner />;
  const errors = s.issues.filter((i) => i.level === "error");
  const warnings = s.issues.filter((i) => i.level === "warning");

  return (
    <div className="grid gap-4 lg:grid-cols-[220px_minmax(0,1fr)_300px]">
      <Card
        title="Add"
        description={
          canEdit ? "Drag onto the canvas" : "View only for your role"
        }
      >
        <div className="space-y-2">
          {(
            [
              [
                "entity",
                "Entity",
                Building2,
                "S corp, partnership, C corp, Schedule C or disregarded LLC",
              ],
              [
                "person",
                "Person",
                User,
                "An individual or couple filing a 1040",
              ],
              [
                "outside",
                "Outside owner",
                Briefcase,
                "An investor outside this plan, such as another company. No owner needed above it.",
              ],
            ] as const
          ).map(([kind, label, Icon, help]) => (
            <div
              key={kind}
              draggable={canEdit}
              onDragStart={(ev) => {
                ev.dataTransfer.setData("application/ez-node", kind);
                ev.dataTransfer.effectAllowed = "move";
              }}
              onClick={() =>
                canEdit &&
                setDraft({ kind, editing: null, x: 0, y: 0 } as Draft)
              }
              className={cx(
                "flex items-start gap-2 rounded-md border border-slate-200 bg-white p-2.5",
                canEdit
                  ? "cursor-grab hover:border-brand-300 hover:bg-brand-50"
                  : "opacity-50",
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
          <p>
            Drag from an owner&apos;s bottom dot to an entity to add a share.
          </p>
          <p>
            Click a line to change the percent or remove it. Click a box to edit
            it.
          </p>
          <p>Dashed lines are passive owners.</p>
          <p>
            Outside owners get their K-1 or dividend only. Their own taxes are
            not modeled.
          </p>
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
          onNodesChange={(changes) =>
            setNodes((ns) => applyNodeChanges(changes, ns))
          }
          onNodeDragStop={(_, __, moved) =>
            void savePositions(
              moved.map((n) => ({
                id: n.id,
                x: Math.round(n.position.x),
                y: Math.round(n.position.y),
              })),
            )
          }
          onConnect={onConnect}
          onEdgeClick={(_, e) => {
            const o = (e.data as { ownership: Ownership }).ownership;
            if (canEdit)
              setShare({
                owner_id: o.owner_id,
                owner_kind: o.owner_kind,
                owned_entity_id: o.owned_entity_id,
                editing: o,
              });
          }}
          onNodeClick={(_, n) => {
            if (!canEdit) return;
            if (n.type === "entity")
              setDraft({
                kind: "entity",
                editing: (n.data as EntityData).entity,
                x: 0,
                y: 0,
              });
            else if (n.type === "outside")
              setDraft({
                kind: "outside",
                editing: (n.data as OutsideData).outside,
                x: 0,
                y: 0,
              });
            else
              setDraft({
                kind: "person",
                editing: (n.data as PersonData).person,
                x: 0,
                y: 0,
              });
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
              <Button
                size="sm"
                variant="secondary"
                icon={<LayoutGrid className="h-4 w-4" />}
                onClick={() => void tidy()}
              >
                Tidy layout
              </Button>
            )
          }
        >
          {s.issues.length === 0 ? (
            <p className="text-sm text-emerald-700">
              Every entity is owned 100% and the structure has no loops.
            </p>
          ) : (
            <ul className="space-y-2 text-sm">
              {[...errors, ...warnings].map((i) => (
                <li key={i.message} className="flex gap-2">
                  <Badge tone={i.level === "error" ? "bad" : "warn"}>
                    {i.level === "error" ? "Fix" : "Check"}
                  </Badge>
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
                    className={
                      canEdit ? "cursor-pointer hover:bg-slate-50" : ""
                    }
                    onClick={() =>
                      canEdit &&
                      setShare({
                        owner_id: o.owner_id,
                        owner_kind: o.owner_kind,
                        owned_entity_id: o.owned_entity_id,
                        editing: o,
                      })
                    }
                  >
                    <td className="text-xs">
                      <span className="font-medium">
                        {names.get(o.owner_id)}
                      </span>
                      <span className="text-slate-400"> owns </span>
                      <span className="font-medium">
                        {names.get(o.owned_entity_id)}
                      </span>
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
          owned={
            draft.editing
              ? s.ownership
                  .filter((o) => o.owned_entity_id === draft.editing!.id)
                  .reduce((a, o) => a + Number(o.profit_pct), 0)
              : 0
          }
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
      {draft?.kind === "outside" && (
        <OutsideEditor
          base={base}
          draft={draft}
          onClose={() => setDraft(null)}
          onSaved={load}
          onDelete={(x) =>
            setConfirmReq({
              title: `Delete ${x.name}?`,
              body: "This removes the outside owner and its ownership lines. The entities it owned will be under 100% until you reassign the shares.",
              confirmLabel: "Delete outside owner",
              run: async () => {
                await del(`${base}/outside-owners/${x.id}`);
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
          ownedForm={
            s.entities.find((e) => e.id === share.owned_entity_id)
              ?.return_form ?? ""
          }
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

function Footer({
  form,
  saving,
  onClose,
  label,
  onDelete,
}: {
  form: string;
  saving: boolean;
  onClose: () => void;
  label: string;
  onDelete?: () => void;
}) {
  return (
    <>
      {onDelete && (
        <Button
          variant="danger"
          className="mr-auto"
          icon={<Trash2 className="h-4 w-4" />}
          onClick={onDelete}
        >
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
  owned,
  onClose,
  onSaved,
  onDelete,
}: {
  base: string;
  draft: Extract<Draft, { kind: "entity" }>;
  owned: number;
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
      footer={
        <Footer
          form="f-se"
          saving={saving}
          onClose={onClose}
          label={e ? "Save" : "Add entity"}
          onDelete={e ? () => onDelete(e) : undefined}
        />
      }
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
                : post(`${base}/entities`, {
                    ...f,
                    diagram_x: draft.x,
                    diagram_y: draft.y,
                  }),
            e ? "Entity updated." : "Entity added.",
          );
        }}
      >
        <Field label="Legal name" htmlFor="sen">
          <Input
            id="sen"
            autoFocus
            required
            value={f.legal_name}
            onChange={(x) => setF({ ...f, legal_name: x.target.value })}
          />
        </Field>
        <Field label="Return" htmlFor="ser">
          <Select
            id="ser"
            value={f.return_form}
            onChange={(x) => setF({ ...f, return_form: x.target.value })}
          >
            {RETURN_FORMS.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}
              </option>
            ))}
          </Select>
        </Field>
        <div className="grid grid-cols-2 gap-4">
          <Field label="State" htmlFor="ses">
            <Select
              id="ses"
              value={f.state}
              onChange={(x) => setF({ ...f, state: x.target.value })}
            >
              {STATES.map((x) => (
                <option key={x.value} value={x.value}>
                  {x.label}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Books from" htmlFor="seb">
            <Select
              id="seb"
              value={f.books_source}
              onChange={(x) => setF({ ...f, books_source: x.target.value })}
            >
              {BOOKS_SOURCES.map((b) => (
                <option key={b.value} value={b.value}>
                  {b.short}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <label className="flex items-start gap-2 text-sm text-slate-700">
          <input
            type="checkbox"
            className="mt-0.5"
            checked={f.sstb}
            onChange={(x) => setF({ ...f, sstb: x.target.checked })}
          />
          <span>Specified service trade or business, Sec. 199A(d)(2)</span>
        </label>
        {(f.state === "MD" || f.state === "VA") &&
          (f.return_form === "1120-S" || f.return_form === "1065") && (
            <label className="flex items-start gap-2 text-sm text-slate-700">
              <input
                type="checkbox"
                className="mt-0.5"
                checked={f.ptet_elected}
                onChange={(x) => setF({ ...f, ptet_elected: x.target.checked })}
              />
              <span>Pass-through entity tax elected for this year</span>
            </label>
          )}
        {e && owned < 100 && (
          <div className="rounded-md border border-dashed border-slate-300 bg-slate-50 p-3">
            <p className="text-sm text-slate-700">
              {pct(owned)} is assigned. Give the other {pct(100 - owned)} to
              owners you are not modeling?
            </p>
            <Button
              size="sm"
              variant="secondary"
              className="mt-2"
              icon={<PieChart className="h-4 w-4" />}
              loading={saving}
              onClick={() =>
                void save(
                  () => post(`${base}/entities/${e.id}/other-owners`, {}),
                  "Other owners added.",
                )
              }
            >
              Other owners (not modeled)
            </Button>
          </div>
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
      footer={
        <Footer
          form="f-sp"
          saving={saving}
          onClose={onClose}
          label={t ? "Save" : "Add person"}
          onDelete={t ? () => onDelete(t) : undefined}
        />
      }
    >
      <form
        id="f-sp"
        className="space-y-4"
        onSubmit={(ev) => {
          ev.preventDefault();
          const body = {
            ...f,
            type: f.filing_status === "mfj" ? "couple" : "individual",
          };
          void save(
            () =>
              t
                ? patch(`${base}/taxpayers/${t.id}`, body)
                : post(`${base}/taxpayers`, {
                    ...body,
                    diagram_x: draft.x,
                    diagram_y: draft.y,
                  }),
            t ? "Person updated." : "Person added.",
          );
        }}
      >
        <Field label="Name" htmlFor="spn">
          <Input
            id="spn"
            autoFocus
            required
            value={f.display_name}
            onChange={(x) => setF({ ...f, display_name: x.target.value })}
          />
        </Field>
        <div className="grid grid-cols-2 gap-4">
          <Field label="Filing status" htmlFor="spf">
            <Select
              id="spf"
              value={f.filing_status}
              onChange={(x) => setF({ ...f, filing_status: x.target.value })}
            >
              {Object.entries(FILING_STATUS).map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="State of residence" htmlFor="sps">
            <Select
              id="sps"
              value={f.state}
              onChange={(x) => setF({ ...f, state: x.target.value })}
            >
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

function OutsideEditor({
  base,
  draft,
  onClose,
  onSaved,
  onDelete,
}: {
  base: string;
  draft: Extract<Draft, { kind: "outside" }>;
  onClose: () => void;
  onSaved: () => Promise<void>;
  onDelete: (x: OutsideOwner) => void;
}) {
  const x = draft.editing;
  const [f, setF] = useState({
    name: x?.name ?? "",
    owner_type: x?.owner_type ?? ("corporation" as OutsideType),
    note: x?.note ?? "",
  });
  const { saving, error, save } = useSaver(onSaved, onClose);
  return (
    <Modal
      open
      onOpenChange={(o) => !o && onClose()}
      title={x ? `Edit ${x.name}` : "Add outside owner"}
      description="An investor outside this plan. It needs no owner above it. The entity is still computed in full; this owner's share stops at its K-1 or dividend and reaches no one's 1040."
      footer={
        <Footer
          form="f-so"
          saving={saving}
          onClose={onClose}
          label={x ? "Save" : "Add outside owner"}
          onDelete={x ? () => onDelete(x) : undefined}
        />
      }
    >
      <form
        id="f-so"
        className="space-y-4"
        onSubmit={(ev) => {
          ev.preventDefault();
          void save(
            () =>
              x
                ? patch(`${base}/outside-owners/${x.id}`, f)
                : post(`${base}/outside-owners`, {
                    ...f,
                    diagram_x: draft.x,
                    diagram_y: draft.y,
                  }),
            x ? "Outside owner updated." : "Outside owner added.",
          );
        }}
      >
        <Field label="Name" htmlFor="son">
          <Input
            id="son"
            autoFocus
            required
            maxLength={200}
            value={f.name}
            onChange={(v) => setF({ ...f, name: v.target.value })}
          />
        </Field>
        <Field
          label="Type"
          htmlFor="sot"
          hint="Used to check S corporation eligibility, Sec. 1361(b)."
        >
          <Select
            id="sot"
            value={f.owner_type}
            onChange={(v) =>
              setF({ ...f, owner_type: v.target.value as OutsideType })
            }
          >
            {OUTSIDE_TYPES.map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Note" htmlFor="sonote">
          <Input
            id="sonote"
            value={f.note}
            onChange={(v) => setF({ ...f, note: v.target.value })}
          />
        </Field>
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
          onDelete={
            o
              ? () =>
                  void save(
                    () => del(`${base}/ownership/${o.id}`),
                    "Share removed.",
                  )
              : undefined
          }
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
                    ...(draft.owner_kind === "taxpayer"
                      ? { owner_taxpayer_id: draft.owner_id }
                      : draft.owner_kind === "outside"
                        ? { owner_outside_id: draft.owner_id }
                        : { owner_entity_id: draft.owner_id }),
                  }),
            o ? "Share updated." : "Share added.",
          );
        }}
      >
        <Field label="Profit share (%)" htmlFor="shp">
          <Input
            id="shp"
            autoFocus
            required
            inputMode="decimal"
            value={f.profit_pct}
            onChange={(x) => setF({ ...f, profit_pct: x.target.value })}
          />
        </Field>
        {draft.owner_kind === "taxpayer" && (
          <label className="flex items-start gap-2 text-sm text-slate-700">
            <input
              type="checkbox"
              className="mt-0.5"
              checked={f.material_participation}
              onChange={(x) =>
                setF({ ...f, material_participation: x.target.checked })
              }
            />
            <span>Materially participates (otherwise passive, Sec. 469)</span>
          </label>
        )}
        {ownedForm === "1065" && (
          <label className="flex items-start gap-2 text-sm text-slate-700">
            <input
              type="checkbox"
              className="mt-0.5"
              checked={f.limited_partner}
              onChange={(x) =>
                setF({ ...f, limited_partner: x.target.checked })
              }
            />
            <span>
              Limited partner: no SE tax except guaranteed payments, Sec.
              1402(a)(13)
            </span>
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
            People, companies and outside owners shared by every plan for this
            family. A company you add here becomes its own company record,
            linked to this family. Arrows point from owner to owned entity;
            income flows back up to the owners, tier by tier.
          </p>
        </div>
        <ReactFlowProvider>
          <Designer />
        </ReactFlowProvider>
      </main>
    </>
  );
}
