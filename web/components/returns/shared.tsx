"use client";

import { CheckCircle2, Circle } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import {
  Alert,
  Badge,
  Button,
  Card,
  Field,
  Input,
  Select,
  cx,
} from "@/components/ui";
import { patch, post } from "@/lib/api";
import { dateTime, friendly, money } from "@/lib/format";
import {
  type Check,
  type ReturnStatus,
  STATUS_LABEL,
  type Section,
  type TaxReturn,
} from "@/lib/returns";

export function Num({
  v,
  className,
}: {
  v: string | null | undefined;
  className?: string;
}) {
  return (
    <span className={cx("tabular-nums", className)}>
      {v === null || v === undefined || v === "" ? "" : money(v)}
    </span>
  );
}

export function SignOff({
  path,
  section,
  onChange,
}: {
  path: string;
  section: Section;
  onChange: () => void;
}) {
  const [busy, setBusy] = useState(false);
  async function act(action: "prepare" | "review" | "clear") {
    setBusy(true);
    try {
      await post(`${path}/signoff`, { section: section.key, action });
      onChange();
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
      {section.prepared_by ? (
        <span className="inline-flex items-center gap-1">
          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
          Prepared by {section.prepared_by} {dateTime(section.prepared_at)}
        </span>
      ) : (
        <Button
          size="sm"
          variant="secondary"
          loading={busy}
          onClick={() => act("prepare")}
        >
          Sign off as preparer
        </Button>
      )}
      {section.reviewed_by ? (
        <span className="inline-flex items-center gap-1">
          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
          Reviewed by {section.reviewed_by} {dateTime(section.reviewed_at)}
        </span>
      ) : (
        section.prepared_by && (
          <Button
            size="sm"
            variant="secondary"
            loading={busy}
            onClick={() => act("review")}
          >
            Sign off as reviewer
          </Button>
        )
      )}
      {section.prepared_by && (
        <Button
          size="sm"
          variant="ghost"
          loading={busy}
          onClick={() => act("clear")}
        >
          Clear
        </Button>
      )}
    </div>
  );
}

export function Checks({ checks }: { checks: Check[] }) {
  return (
    <ul className="grid gap-1.5 sm:grid-cols-2">
      {checks.map((c) => (
        <li key={c.key} className="flex items-start gap-2 text-sm">
          {c.ok ? (
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
          ) : (
            <Circle className="mt-0.5 h-4 w-4 shrink-0 text-amber-500" />
          )}
          <span className={c.ok ? "text-slate-600" : "text-slate-900"}>
            {c.label}
          </span>
        </li>
      ))}
    </ul>
  );
}

export function Flags({ flags }: { flags: string[] }) {
  if (!flags.length) return null;
  return (
    <Alert tone="warn" title="Review points">
      <ul className="list-disc space-y-0.5 pl-4">
        {flags.map((f) => (
          <li key={f}>{f}</li>
        ))}
      </ul>
    </Alert>
  );
}

export function ReturnHeader({
  path,
  ret,
  checks,
  notice,
  ratesVerified,
  onChange,
}: {
  path: string;
  ret: TaxReturn;
  checks: Check[];
  notice: string;
  ratesVerified: boolean;
  onChange: () => void;
}) {
  const [preparer, setPreparer] = useState(ret.preparer);
  const [reviewer, setReviewer] = useState(ret.reviewer);
  const [due, setDue] = useState(ret.due_date ?? "");
  const [busy, setBusy] = useState(false);
  async function save(body: Record<string, unknown>) {
    setBusy(true);
    try {
      await patch(path, body);
      onChange();
      toast.success("Saved");
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy(false);
    }
  }
  const open = checks.filter((c) => !c.ok).length;
  return (
    <Card
      title={
        <span className="flex flex-wrap items-center gap-2">
          {ret.name} | {ret.return_form} | {ret.tax_year}
          <Badge
            tone={
              ret.status === "filed"
                ? "brand"
                : ret.status === "ready"
                  ? "good"
                  : "neutral"
            }
          >
            {STATUS_LABEL[ret.status]}
          </Badge>
        </span>
      }
      description={`Period end ${ret.period_end}. ${open ? `${open} open item${open === 1 ? "" : "s"}.` : "All checks clear."}`}
      actions={
        <Select
          aria-label="Status"
          value={ret.status}
          disabled={busy}
          onChange={(e) => save({ status: e.target.value as ReturnStatus })}
          className="w-44"
        >
          {(Object.keys(STATUS_LABEL) as ReturnStatus[]).map((s) => (
            <option key={s} value={s}>
              {STATUS_LABEL[s]}
            </option>
          ))}
        </Select>
      }
    >
      <div className="space-y-4">
        <p className="text-xs text-slate-500">{notice}</p>
        {!ratesVerified && (
          <Alert tone="warn">
            The {ret.tax_year} rate table is not verified by a Partner yet.
            Computed tax figures are provisional.
          </Alert>
        )}
        <div className="grid gap-3 sm:grid-cols-4">
          <Field label="Preparer" htmlFor="r-prep">
            <Input
              id="r-prep"
              value={preparer}
              onChange={(e) => setPreparer(e.target.value)}
            />
          </Field>
          <Field label="Reviewer" htmlFor="r-rev">
            <Input
              id="r-rev"
              value={reviewer}
              onChange={(e) => setReviewer(e.target.value)}
            />
          </Field>
          <Field label="Due date (no extension)" htmlFor="r-due">
            <Input
              id="r-due"
              type="date"
              value={due}
              onChange={(e) => setDue(e.target.value)}
            />
          </Field>
          <div className="flex items-end">
            <Button
              variant="secondary"
              loading={busy}
              onClick={() =>
                save({ preparer, reviewer, ...(due ? { due_date: due } : {}) })
              }
            >
              Save
            </Button>
          </div>
        </div>
        <Checks checks={checks} />
      </div>
    </Card>
  );
}

export function SectionCard({
  path,
  ret,
  sectionKey,
  title,
  description,
  actions,
  children,
  onChange,
}: {
  path: string;
  ret: TaxReturn;
  sectionKey: string;
  title: string;
  description?: React.ReactNode;
  actions?: React.ReactNode;
  children: React.ReactNode;
  onChange: () => void;
}) {
  const section = ret.sections.find((s) => s.key === sectionKey);
  return (
    <Card title={title} description={description} actions={actions}>
      <div className="space-y-4">
        {children}
        {section && (
          <div className="border-t border-slate-100 pt-3">
            <SignOff path={path} section={section} onChange={onChange} />
          </div>
        )}
      </div>
    </Card>
  );
}

export const th =
  "px-3 py-2 text-left text-xs font-medium uppercase tracking-wide text-slate-500";
export const thr = cx(th, "text-right");
export const td = "px-3 py-1.5";
export const tdr = "px-3 py-1.5 text-right tabular-nums";
