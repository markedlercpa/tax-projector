"use client";

import {
  CheckCircle2,
  Circle,
  CircleDashed,
  Lock,
  MinusCircle,
  Plus,
  Trash2,
  Unlock,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import ConfirmDialog, { type ConfirmRequest } from "@/components/ConfirmDialog";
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
  Sheet,
  Spinner,
  cx,
} from "@/components/ui";
import { ApiError, del, get, patch, post } from "@/lib/api";
import {
  type CloseDetail,
  type CloseTask,
  lastMonthEnd,
  monthEndOf,
  monthLabel,
} from "@/lib/finance";
import { dateOnly, dateTime, friendly } from "@/lib/format";

const STATUS: Record<
  CloseTask["status"],
  { label: string; tone: "neutral" | "info" | "warn" | "good" }
> = {
  open: { label: "Open", tone: "neutral" },
  in_progress: { label: "In progress", tone: "info" },
  prepared: { label: "Prepared", tone: "warn" },
  reviewed: { label: "Reviewed", tone: "good" },
  na: { label: "Not applicable", tone: "neutral" },
};

export default function ClosePage() {
  const { overview, base, reload } = useFinance();
  const o = overview!;
  const [selected, setSelected] = useState<string>("");
  const [detail, setDetail] = useState<CloseDetail | null>(null);
  const [newOpen, setNewOpen] = useState(false);
  const [taskOpen, setTaskOpen] = useState(false);
  const [edit, setEdit] = useState<CloseTask | null>(null);
  const [confirmReq, setConfirmReq] = useState<ConfirmRequest | null>(null);
  const [filter, setFilter] = useState("all");

  useEffect(() => {
    if (!selected && o.closes[0]) setSelected(o.closes[0].id);
    if (selected && !o.closes.find((c) => c.id === selected))
      setSelected(o.closes[0]?.id ?? "");
  }, [o.closes, selected]);

  const load = useCallback(async () => {
    if (!selected) return setDetail(null);
    try {
      setDetail(await get<CloseDetail>(`${base}/finance/close/${selected}`));
    } catch (e) {
      toast.error(friendly(e));
    }
  }, [base, selected]);
  useEffect(() => {
    void load();
  }, [load]);

  const locked = detail?.status === "closed";
  const canEdit = o.can_edit && !locked;

  async function act(t: CloseTask, action: string) {
    try {
      setDetail(
        await post<CloseDetail>(`${base}/finance/close-tasks/${t.id}/action`, {
          action,
        }),
      );
      void reload();
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  async function lock(unlock = false) {
    if (!detail) return;
    try {
      setDetail(
        await post<CloseDetail>(
          `${base}/finance/close/${detail.id}/${unlock ? "reopen" : "lock"}`,
        ),
      );
      toast.success(unlock ? "Month reopened" : "Month closed");
      void reload();
    } catch (e) {
      const extra =
        e instanceof ApiError && e.details.length
          ? `: ${e.details.slice(0, 5).join(", ")}`
          : "";
      toast.error(friendly(e) + extra);
    }
  }

  const sections = useMemo(() => {
    const out: [string, CloseTask[]][] = [];
    for (const t of detail?.tasks ?? []) {
      if (filter === "mine-open" && ["reviewed", "na"].includes(t.status))
        continue;
      if (filter === "review" && t.status !== "prepared") continue;
      const last = out.at(-1);
      if (last && last[0] === t.section) last[1].push(t);
      else out.push([t.section, [t]]);
    }
    return out;
  }, [detail, filter]);

  const pct =
    detail && detail.counts.total
      ? Math.round((detail.counts.done * 100) / detail.counts.total)
      : 0;

  return (
    <div className="grid gap-6 lg:grid-cols-[260px_1fr]">
      <Card
        title="Closes"
        padded={false}
        actions={
          o.can_edit && (
            <Button
              size="sm"
              icon={<Plus className="h-4 w-4" />}
              onClick={() => setNewOpen(true)}
            >
              New
            </Button>
          )
        }
      >
        {o.closes.length === 0 ? (
          <p className="px-5 py-4 text-sm text-slate-500">No closes yet.</p>
        ) : (
          <ul>
            {o.closes.map((c) => (
              <li key={c.id}>
                <button
                  onClick={() => setSelected(c.id)}
                  className={cx(
                    "flex w-full items-center justify-between border-b border-slate-100 px-5 py-3 text-left text-sm",
                    selected === c.id ? "bg-brand-50" : "hover:bg-slate-50",
                  )}
                >
                  <span className="font-medium">
                    {monthLabel(c.period_end)}
                  </span>
                  <span className="flex items-center gap-2 text-xs text-slate-500">
                    {c.counts.done}/{c.counts.total}
                    {c.status === "closed" ? (
                      <Lock className="h-3.5 w-3.5 text-emerald-600" />
                    ) : null}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <div className="space-y-4">
        {!selected ? (
          <EmptyState
            title="Start a month-end close"
            description="Each close starts from the firm checklist, or rolls forward last month's tasks and assignees."
            action={
              o.can_edit && (
                <Button onClick={() => setNewOpen(true)}>New close</Button>
              )
            }
          />
        ) : !detail ? (
          <Spinner />
        ) : (
          <>
            <Card
              title={`${monthLabel(detail.period_end)} close`}
              description={
                locked
                  ? `Closed by ${detail.closed_by} on ${dateTime(detail.closed_at)}`
                  : `${detail.counts.done} of ${detail.counts.total} tasks done, ${detail.counts.prepared} waiting for review${detail.overdue ? `, ${detail.overdue} overdue` : ""}`
              }
              actions={
                <>
                  <Select
                    value={filter}
                    onChange={(e) => setFilter(e.target.value)}
                    className="h-8 w-40"
                    aria-label="Filter tasks"
                  >
                    <option value="all">All tasks</option>
                    <option value="mine-open">Not done</option>
                    <option value="review">Ready for review</option>
                  </Select>
                  {canEdit && (
                    <Button
                      size="sm"
                      variant="secondary"
                      icon={<Plus className="h-4 w-4" />}
                      onClick={() => setTaskOpen(true)}
                    >
                      Task
                    </Button>
                  )}
                  {o.can_close &&
                    (locked ? (
                      <Button
                        size="sm"
                        variant="secondary"
                        icon={<Unlock className="h-4 w-4" />}
                        onClick={() => void lock(true)}
                      >
                        Reopen
                      </Button>
                    ) : (
                      <Button
                        size="sm"
                        icon={<Lock className="h-4 w-4" />}
                        onClick={() => void lock()}
                      >
                        Close month
                      </Button>
                    ))}
                  {o.can_close && !locked && (
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label="Delete close"
                      onClick={() =>
                        setConfirmReq({
                          title: `Delete the ${monthLabel(detail.period_end)} close?`,
                          body: "Every task, note and sign-off for this month is removed. The books are not changed.",
                          confirmLabel: "Delete close",
                          run: async () => {
                            await del(`${base}/finance/close/${detail.id}`);
                            setSelected("");
                            await reload();
                          },
                        })
                      }
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  )}
                </>
              }
            >
              <div
                className="h-2 w-full overflow-hidden rounded-full bg-slate-100"
                aria-label={`${pct}% done`}
              >
                <div
                  className="h-full bg-emerald-500"
                  style={{ width: `${pct}%` }}
                />
              </div>
              <div className="mt-4 grid gap-2 sm:grid-cols-3">
                {Object.entries(detail.checks).map(([k, c]) => (
                  <div
                    key={k}
                    className="rounded-md border border-slate-200 px-3 py-2 text-xs"
                  >
                    <p className="flex items-center gap-1.5 font-medium capitalize text-slate-700">
                      <span
                        className={cx(
                          "h-2 w-2 rounded-full",
                          c.status === "pass"
                            ? "bg-emerald-500"
                            : c.status === "fail"
                              ? "bg-rose-500"
                              : "bg-slate-300",
                        )}
                      />
                      {k.replaceAll("_", " ")}
                    </p>
                    <p className="mt-0.5 text-slate-500">{c.detail}</p>
                  </div>
                ))}
              </div>
            </Card>

            {sections.map(([section, tasks]) => (
              <Card key={section} title={section} padded={false}>
                <ul>
                  {tasks.map((t) => {
                    const overdue =
                      !["reviewed", "na"].includes(t.status) &&
                      t.due_date < new Date().toISOString().slice(0, 10);
                    const Icon =
                      t.status === "reviewed"
                        ? CheckCircle2
                        : t.status === "na"
                          ? MinusCircle
                          : t.status === "open"
                            ? Circle
                            : CircleDashed;
                    return (
                      <li
                        key={t.id}
                        className="flex flex-wrap items-center gap-3 border-b border-slate-100 px-5 py-3 last:border-0"
                      >
                        <Icon
                          className={cx(
                            "h-5 w-5 shrink-0",
                            t.status === "reviewed"
                              ? "text-emerald-600"
                              : t.status === "prepared"
                                ? "text-amber-500"
                                : "text-slate-400",
                          )}
                        />
                        <button
                          className="min-w-0 flex-1 text-left"
                          onClick={() => setEdit(t)}
                        >
                          <p
                            className={cx(
                              "text-sm font-medium",
                              t.status === "na" &&
                                "text-slate-400 line-through",
                            )}
                          >
                            {t.title}
                          </p>
                          <p className="text-xs text-slate-500">
                            Due {dateOnly(t.due_date)} (business day {t.due_day}
                            ){t.assignee && ` · ${t.assignee}`}
                            {t.prepared_by && ` · prepared by ${t.prepared_by}`}
                            {t.reviewed_by && ` · reviewed by ${t.reviewed_by}`}
                          </p>
                        </button>
                        {t.check && (
                          <Badge
                            tone={
                              t.check.status === "pass"
                                ? "good"
                                : t.check.status === "fail"
                                  ? "bad"
                                  : "neutral"
                            }
                          >
                            Check: {t.check.status}
                          </Badge>
                        )}
                        {overdue && <Badge tone="bad">Overdue</Badge>}
                        <Badge tone={STATUS[t.status].tone}>
                          {STATUS[t.status].label}
                        </Badge>
                        {canEdit && (
                          <div className="flex gap-1">
                            {(t.status === "open" ||
                              t.status === "in_progress") && (
                              <Button
                                size="sm"
                                variant="secondary"
                                onClick={() => void act(t, "prepare")}
                              >
                                Mark prepared
                              </Button>
                            )}
                            {t.status === "open" && (
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => void act(t, "na")}
                              >
                                N/A
                              </Button>
                            )}
                            {t.status === "prepared" && (
                              <Button
                                size="sm"
                                onClick={() => void act(t, "review")}
                              >
                                Review
                              </Button>
                            )}
                            {t.status !== "open" && (
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => void act(t, "reopen")}
                              >
                                Reopen
                              </Button>
                            )}
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              </Card>
            ))}
          </>
        )}
      </div>

      <NewCloseModal
        open={newOpen}
        onOpenChange={setNewOpen}
        onCreated={(id) => setSelected(id)}
      />
      {detail && (
        <TaskModal
          open={taskOpen}
          onOpenChange={setTaskOpen}
          closeId={detail.id}
          onSaved={setDetail}
        />
      )}
      <TaskSheet
        task={edit}
        canEdit={canEdit}
        onClose={() => setEdit(null)}
        onSaved={(d) => {
          setDetail(d);
          setEdit(null);
        }}
        onDelete={(t) =>
          setConfirmReq({
            title: `Delete "${t.title}"?`,
            body: "The task is removed from this month only. Next month rolls forward from what is left.",
            confirmLabel: "Delete task",
            run: async () => {
              await del(`${base}/finance/close-tasks/${t.id}`);
              setEdit(null);
              await load();
            },
          })
        }
      />
      <ConfirmDialog request={confirmReq} onClose={() => setConfirmReq(null)} />
    </div>
  );
}

function NewCloseModal({
  open,
  onOpenChange,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  onCreated: (id: string) => void;
}) {
  const { eBase, reload } = useFinance();
  const [period, setPeriod] = useState(lastMonthEnd());
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  async function run() {
    setBusy(true);
    setErr("");
    try {
      const c = await post<CloseDetail>(`${eBase}/close`, {
        period_end: monthEndOf(period),
      });
      await reload();
      onCreated(c.id);
      onOpenChange(false);
    } catch (e) {
      setErr(friendly(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      open={open}
      onOpenChange={onOpenChange}
      title="New month-end close"
      description="Tasks roll forward from the latest earlier close, with assignees. The first close uses the firm checklist."
      footer={
        <>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={run} loading={busy}>
            Create
          </Button>
        </>
      }
    >
      {err && <Alert tone="bad">{err}</Alert>}
      <Field label="Month end">
        <Input
          type="date"
          value={period}
          onChange={(e) => setPeriod(e.target.value)}
        />
      </Field>
    </Modal>
  );
}

function TaskModal({
  open,
  onOpenChange,
  closeId,
  onSaved,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  closeId: string;
  onSaved: (d: CloseDetail) => void;
}) {
  const { base } = useFinance();
  const [f, setF] = useState({
    section: "Review and reporting",
    title: "",
    description: "",
    due_day: "5",
    assignee: "",
    reviewer: "",
  });
  const [err, setErr] = useState("");
  async function run() {
    setErr("");
    try {
      onSaved(
        await post<CloseDetail>(`${base}/finance/close/${closeId}/tasks`, {
          ...f,
          due_day: Number(f.due_day),
        }),
      );
      setF({ ...f, title: "", description: "" });
      onOpenChange(false);
    } catch (e) {
      setErr(friendly(e));
    }
  }
  return (
    <Modal
      open={open}
      onOpenChange={onOpenChange}
      title="Add a task"
      footer={
        <>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={run} disabled={!f.title.trim()}>
            Add
          </Button>
        </>
      }
    >
      {err && <Alert tone="bad">{err}</Alert>}
      <TaskFields f={f} setF={setF} />
    </Modal>
  );
}

type TaskForm = {
  section: string;
  title: string;
  description: string;
  due_day: string;
  assignee: string;
  reviewer: string;
};

function TaskFields({
  f,
  setF,
  disabled,
}: {
  f: TaskForm;
  setF: (f: TaskForm) => void;
  disabled?: boolean;
}) {
  return (
    <>
      <Field label="Section">
        <Input
          value={f.section}
          disabled={disabled}
          onChange={(e) => setF({ ...f, section: e.target.value })}
        />
      </Field>
      <Field label="Task">
        <Input
          value={f.title}
          disabled={disabled}
          onChange={(e) => setF({ ...f, title: e.target.value })}
        />
      </Field>
      <Field label="Instructions">
        <textarea
          className="block h-20 w-full rounded-md border border-slate-300 p-2 text-sm"
          value={f.description}
          disabled={disabled}
          onChange={(e) => setF({ ...f, description: e.target.value })}
        />
      </Field>
      <div className="grid grid-cols-3 gap-3">
        <Field label="Due (business day)">
          <Input
            type="number"
            min={0}
            max={60}
            value={f.due_day}
            disabled={disabled}
            onChange={(e) => setF({ ...f, due_day: e.target.value })}
          />
        </Field>
        <Field label="Preparer">
          <Input
            value={f.assignee}
            disabled={disabled}
            onChange={(e) => setF({ ...f, assignee: e.target.value })}
            placeholder="Name or email"
          />
        </Field>
        <Field label="Reviewer">
          <Input
            value={f.reviewer}
            disabled={disabled}
            onChange={(e) => setF({ ...f, reviewer: e.target.value })}
            placeholder="Name or email"
          />
        </Field>
      </div>
    </>
  );
}

function TaskSheet({
  task,
  canEdit,
  onClose,
  onSaved,
  onDelete,
}: {
  task: CloseTask | null;
  canEdit: boolean;
  onClose: () => void;
  onSaved: (d: CloseDetail) => void;
  onDelete: (t: CloseTask) => void;
}) {
  const { base } = useFinance();
  const [f, setF] = useState<TaskForm>({
    section: "",
    title: "",
    description: "",
    due_day: "5",
    assignee: "",
    reviewer: "",
  });
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (task)
      setF({
        section: task.section,
        title: task.title,
        description: task.description,
        due_day: String(task.due_day),
        assignee: task.assignee,
        reviewer: task.reviewer,
      });
    setNotes(task?.notes ?? "");
  }, [task]);
  async function save() {
    if (!task) return;
    setBusy(true);
    try {
      onSaved(
        await patch<CloseDetail>(`${base}/finance/close-tasks/${task.id}`, {
          ...f,
          due_day: Number(f.due_day),
          notes,
        }),
      );
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Sheet
      open={!!task}
      onOpenChange={(o) => !o && onClose()}
      title={task?.title ?? ""}
      subtitle={task?.section}
    >
      {task && (
        <div className="space-y-4">
          {task.check && (
            <Alert
              tone={
                task.check.status === "pass"
                  ? "good"
                  : task.check.status === "fail"
                    ? "bad"
                    : "info"
              }
            >
              Automated check: {task.check.detail}
            </Alert>
          )}
          <TaskFields f={f} setF={setF} disabled={!canEdit} />
          <Field
            label="Notes and support"
            hint="Where the reconciliation lives, open items, explanations."
          >
            <textarea
              className="block h-28 w-full rounded-md border border-slate-300 p-2 text-sm"
              value={notes}
              disabled={!canEdit}
              onChange={(e) => setNotes(e.target.value)}
            />
          </Field>
          {canEdit && (
            <div className="flex justify-between">
              <Button
                variant="danger"
                icon={<Trash2 className="h-4 w-4" />}
                onClick={() => onDelete(task)}
              >
                Delete
              </Button>
              <Button onClick={save} loading={busy}>
                Save
              </Button>
            </div>
          )}
        </div>
      )}
    </Sheet>
  );
}
