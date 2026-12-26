"use client";

import { FileText, Plus } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import ClientHeader from "@/components/client/ClientHeader";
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
} from "@/components/ui";
import { get, post } from "@/lib/api";
import { friendly } from "@/lib/format";
import { STATUS_LABEL, type Subject, type TaxReturn } from "@/lib/returns";
import type { Workspace } from "@/lib/types";

const TONE = {
  in_prep: "neutral",
  in_review: "info",
  ready: "good",
  filed: "brand",
} as const;

export default function ReturnsPage() {
  const { tenantId } = useParams<{ tenantId: string }>();
  const base = `/t/${tenantId}`;
  const router = useRouter();
  const [ws, setWs] = useState<Workspace | null>(null);
  const [rows, setRows] = useState<TaxReturn[] | null>(null);
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);
  const [subject, setSubject] = useState("");
  const [year, setYear] = useState(String(new Date().getFullYear() - 1));
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    Promise.all([
      get<Workspace>(base),
      get<{ returns: TaxReturn[]; subjects: Subject[] }>(`${base}/returns`),
    ])
      .then(([w, r]) => {
        setWs(w);
        setRows(r.returns);
        setSubjects(r.subjects);
        if (r.subjects[0])
          setSubject(`${r.subjects[0].kind}:${r.subjects[0].id}`);
      })
      .catch((e: unknown) => setError(friendly(e)));
  }, [base]);
  useEffect(load, [load]);

  async function create() {
    const [kind, id] = subject.split(":");
    setBusy(true);
    try {
      const r = await post<TaxReturn>(`${base}/returns`, {
        subject_kind: kind,
        subject_id: id,
        tax_year: Number(year),
      });
      for (const n of r.notes ?? []) toast.message(n);
      // A company's return lives on the company record; open it where it was saved.
      router.push(`/t/${r.tenant_id}/returns/${r.id}`);
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <ClientHeader tenantId={tenantId} name={ws?.name} />
      <main className="mx-auto max-w-6xl space-y-4 px-4 py-8 sm:px-6">
        {error && <Alert tone="bad">{error}</Alert>}
        {!rows && !error && <Spinner />}
        {rows && (
          <Card
            title="Tax compliance returns"
            description="Workpapers for each return: trial balance, book to tax, fixed assets, states and basis for businesses; documents, pre-calculation and prep binder for individuals. Everything here is a draft until reviewed."
            actions={
              <Button
                icon={<Plus className="h-4 w-4" />}
                onClick={() => setOpen(true)}
                disabled={subjects.length === 0}
              >
                New return
              </Button>
            }
            padded={false}
          >
            {rows.length === 0 ? (
              <div className="p-5">
                <EmptyState
                  icon={<FileText className="h-6 w-6" />}
                  title="No returns yet"
                  description="Start a return for a company or a person. A new year carries forward last year's temporary differences, basis and document list."
                />
              </div>
            ) : (
              <table className="w-full text-sm">
                <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="px-5 py-2">Client</th>
                    <th className="px-3 py-2">Form</th>
                    <th className="px-3 py-2">Year</th>
                    <th className="px-3 py-2">Due</th>
                    <th className="px-3 py-2">Sign-offs</th>
                    <th className="px-3 py-2">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {rows.map((r) => {
                    const done = r.sections.filter((s) => s.reviewed_by).length;
                    return (
                      <tr key={r.id} className="hover:bg-slate-50">
                        <td className="px-5 py-2.5">
                          <Link
                            href={`/t/${r.tenant_id}/returns/${r.id}`}
                            className="font-medium text-brand-700 hover:underline"
                          >
                            {r.name}
                          </Link>
                        </td>
                        <td className="px-3 py-2.5">{r.return_form}</td>
                        <td className="px-3 py-2.5 tabular-nums">
                          {r.tax_year}
                        </td>
                        <td className="px-3 py-2.5 tabular-nums">
                          {r.due_date ?? ""}
                        </td>
                        <td className="px-3 py-2.5 tabular-nums">
                          {done} of {r.sections.length} reviewed
                        </td>
                        <td className="px-3 py-2.5">
                          <Badge tone={TONE[r.status]}>
                            {STATUS_LABEL[r.status]}
                          </Badge>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </Card>
        )}
      </main>
      <Modal
        open={open}
        onOpenChange={setOpen}
        title="New return"
        description="If last year's return is in Gameplan, its closing balances carry forward."
        footer={
          <>
            <Button variant="secondary" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button onClick={create} loading={busy}>
              Create
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <Field label="Client" htmlFor="ret-subject">
            <Select
              id="ret-subject"
              value={subject}
              onChange={(e) => setSubject(e.target.value)}
            >
              {subjects.map((s) => (
                <option key={s.id} value={`${s.kind}:${s.id}`}>
                  {s.name} ({s.form})
                </option>
              ))}
            </Select>
          </Field>
          <Field
            label="Tax year"
            htmlFor="ret-year"
            hint="The year the tax year begins. A June 2027 year end is the 2026 return."
          >
            <Input
              id="ret-year"
              type="number"
              value={year}
              onChange={(e) => setYear(e.target.value)}
            />
          </Field>
        </div>
      </Modal>
    </>
  );
}
