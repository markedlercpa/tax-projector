"use client";

import { ArrowRight, CalendarRange, Plus } from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import ClientHeader from "@/components/client/ClientHeader";
import StepProgress from "@/components/StepProgress";
import { Alert, Badge, Button, ButtonLink, Card, EmptyState, Field, Input, Modal, Spinner } from "@/components/ui";
import { get, post } from "@/lib/api";
import { dateOnly, friendly } from "@/lib/format";
import { stepHref } from "@/lib/steps";
import type { Plan, PlanStatus, Workspace } from "@/lib/types";

function lastMonthEnd(): string {
  const d = new Date();
  const end = new Date(d.getFullYear(), d.getMonth(), 0);
  return `${end.getFullYear()}-${String(end.getMonth() + 1).padStart(2, "0")}-${String(end.getDate()).padStart(2, "0")}`;
}

export default function ClientPage() {
  const { tenantId } = useParams<{ tenantId: string }>();
  const router = useRouter();
  const base = `/t/${tenantId}`;
  const [ws, setWs] = useState<Workspace | null>(null);
  const [plans, setPlans] = useState<Plan[] | null>(null);
  const [status, setStatus] = useState<Record<string, PlanStatus>>({});
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ tax_year: String(new Date().getFullYear()), ytd_period_end: lastMonthEnd() });
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");

  const load = useCallback(async () => {
    try {
      const [w, p] = await Promise.all([get<Workspace>(base), get<Plan[]>(`${base}/plans`)]);
      setWs(w);
      setPlans(p);
      const entries = await Promise.all(
        p.map(async (x) => [x.id, await get<PlanStatus>(`${base}/plans/${x.id}/status`)] as const),
      );
      setStatus(Object.fromEntries(entries));
    } catch (e) {
      setError(friendly(e));
    }
  }, [base]);
  useEffect(() => {
    void load();
  }, [load]);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setFormError("");
    try {
      const p = await post<Plan>(`${base}/plans`, { ...form, tax_year: Number(form.tax_year) });
      router.push(stepHref(tenantId, p.id, "setup"));
    } catch (err) {
      setFormError(friendly(err));
      setSaving(false);
    }
  }

  const canCreate = Boolean(ws?.can.create_workspace);
  return (
    <>
      <ClientHeader tenantId={tenantId} name={ws?.name} />
      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        {error && <Alert tone="bad">{error}</Alert>}
        {!plans && !error && <Spinner />}
        {plans && (
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-base font-semibold">Tax plans</h2>
            {canCreate && plans.length > 0 && (
              <Button variant="secondary" icon={<Plus className="h-4 w-4" />} onClick={() => setOpen(true)}>
                New plan
              </Button>
            )}
          </div>
        )}
        {plans && plans.length === 0 && (
          <EmptyState
            icon={<CalendarRange className="h-8 w-8" />}
            title="No plans yet"
            description="A plan covers one tax year. Setup walks you through entities, owners and QuickBooks."
            action={canCreate && <Button onClick={() => setOpen(true)}>Create a plan</Button>}
          />
        )}
        <div className="grid gap-4 md:grid-cols-2">
          {plans?.map((p) => {
            const s = status[p.id];
            const current = s?.steps.find((x) => x.key === s.current_step);
            const done = s?.steps.every((x) => x.state === "complete");
            return (
              <Card key={p.id}>
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <p className="text-lg font-semibold">{p.tax_year} tax plan</p>
                    <p className="text-sm text-slate-500">
                      Books through {dateOnly(p.ytd_period_end)}, {p.basis.toLowerCase()} basis
                    </p>
                  </div>
                  {s && (done ? <Badge tone="good">Draft ready</Badge> : <Badge tone="brand">Next: {current?.label}</Badge>)}
                </div>
                <div className="mt-5">{s ? <StepProgress steps={s.steps} /> : <div className="h-6" />}</div>
                <div className="mt-5 flex justify-end">
                  <ButtonLink
                    size="sm"
                    href={stepHref(tenantId, p.id, s?.current_step ?? "setup")}
                    icon={<ArrowRight className="h-4 w-4" />}
                  >
                    {done ? "Open plan" : `Continue: ${current?.label ?? "Setup"}`}
                  </ButtonLink>
                </div>
              </Card>
            );
          })}
        </div>
      </main>

      <Modal
        open={open}
        onOpenChange={setOpen}
        title="New tax plan"
        description="Books are pulled year to date through the period end you choose."
        footer={
          <>
            <Button variant="secondary" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" form="new-plan" loading={saving}>
              Create plan
            </Button>
          </>
        }
      >
        <form id="new-plan" onSubmit={create} className="grid grid-cols-2 gap-4">
          <Field label="Tax year" htmlFor="ty">
            <Input
              id="ty"
              inputMode="numeric"
              required
              value={form.tax_year}
              onChange={(e) => setForm({ ...form, tax_year: e.target.value })}
            />
          </Field>
          <Field label="Books through" htmlFor="ytd" hint="Must be a month end.">
            <Input
              id="ytd"
              type="date"
              required
              value={form.ytd_period_end}
              onChange={(e) => setForm({ ...form, ytd_period_end: e.target.value })}
            />
          </Field>
          {formError && (
            <div className="col-span-2">
              <Alert tone="bad">{formError}</Alert>
            </div>
          )}
        </form>
      </Modal>
    </>
  );
}
