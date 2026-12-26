"use client";

import {
  Archive,
  ArchiveRestore,
  ArrowRight,
  CalendarRange,
  Pencil,
  Plus,
  Settings,
  Trash2,
} from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import ClientHeader from "@/components/client/ClientHeader";
import ConfirmDialog, { type ConfirmRequest } from "@/components/ConfirmDialog";
import StepProgress from "@/components/StepProgress";
import {
  Alert,
  Badge,
  Button,
  ButtonLink,
  Card,
  EmptyState,
  Field,
  Input,
  Modal,
  Select,
  Spinner,
} from "@/components/ui";
import { toast } from "sonner";
import { del, get, patch, post } from "@/lib/api";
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
  const [form, setForm] = useState({
    tax_year: String(new Date().getFullYear()),
    ytd_period_end: lastMonthEnd(),
  });
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");
  const [confirmReq, setConfirmReq] = useState<ConfirmRequest | null>(null);
  const [editPlan, setEditPlan] = useState<Plan | null>(null);
  const [planForm, setPlanForm] = useState({
    ytd_period_end: "",
    basis: "Accrual",
  });
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [clientForm, setClientForm] = useState({
    name: "",
    ignition_link: "",
    sharepoint_folder: "",
  });

  const load = useCallback(async () => {
    try {
      const [w, p] = await Promise.all([
        get<Workspace>(base),
        get<Plan[]>(`${base}/plans`),
      ]);
      setWs(w);
      setPlans(p);
      const entries = await Promise.all(
        p.map(
          async (x) =>
            [
              x.id,
              await get<PlanStatus>(`${base}/plans/${x.id}/status`),
            ] as const,
        ),
      );
      setStatus(Object.fromEntries(entries));
    } catch (e) {
      setError(friendly(e));
    }
  }, [base]);
  useEffect(() => {
    void load();
  }, [load]);
  useEffect(() => {
    if (ws?.kind === "deal") router.replace(`${base}/deal`);
  }, [ws, base, router]);
  const noun = ws?.kind === "company" ? "company" : "family";

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setFormError("");
    try {
      const p = await post<Plan>(`${base}/plans`, {
        ...form,
        tax_year: Number(form.tax_year),
      });
      router.push(stepHref(tenantId, p.id, "setup"));
    } catch (err) {
      setFormError(friendly(err));
      setSaving(false);
    }
  }

  async function savePlan(e: React.FormEvent) {
    e.preventDefault();
    if (!editPlan) return;
    setSaving(true);
    setFormError("");
    try {
      const body: Record<string, string> = {};
      if (planForm.ytd_period_end !== editPlan.ytd_period_end)
        body.ytd_period_end = planForm.ytd_period_end;
      if (planForm.basis !== editPlan.basis) body.basis = planForm.basis;
      if (Object.keys(body).length)
        await patch(`${base}/plans/${editPlan.id}`, body);
      toast.success("Plan updated.");
      setEditPlan(null);
      await load();
    } catch (err) {
      setFormError(friendly(err));
    } finally {
      setSaving(false);
    }
  }

  const [spCheck, setSpCheck] = useState("");

  async function saveClient(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setFormError("");
    try {
      await patch(base, clientForm);
      toast.success("Saved.");
      setSettingsOpen(false);
      await load();
    } catch (err) {
      setFormError(friendly(err));
    } finally {
      setSaving(false);
    }
  }

  async function checkSharePoint() {
    setSpCheck("Checking...");
    try {
      const r = await get<{
        configured: boolean;
        found: boolean | null;
        error: string;
      }>(`${base}/sharepoint`);
      setSpCheck(
        !r.configured
          ? "SharePoint is not set up for Gameplan yet."
          : r.found
            ? "Folder found in SharePoint."
            : r.error || "Save a folder first.",
      );
    } catch (err) {
      setSpCheck(friendly(err));
    }
  }

  async function setArchived(archived: boolean) {
    try {
      await patch(base, { status: archived ? "archived" : "active" });
      toast.success(
        archived ? "Archived. It is hidden from the list." : "Restored.",
      );
      setSettingsOpen(false);
      await load();
    } catch (err) {
      toast.error(friendly(err));
    }
  }

  const canCreate = Boolean(ws?.can.create_workspace);
  return (
    <>
      <ClientHeader tenantId={tenantId} name={ws?.name} />
      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        {error && <Alert tone="bad">{error}</Alert>}
        {ws?.status === "archived" && (
          <div className="mb-4">
            <Alert tone="warn">
              This {noun} is archived and hidden from the list.{" "}
              {canCreate && (
                <button
                  className="font-medium underline"
                  onClick={() => void setArchived(false)}
                >
                  Restore it
                </button>
              )}
            </Alert>
          </div>
        )}
        {!plans && !error && <Spinner />}
        {plans && (
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-base font-semibold">
              {ws?.kind === "company" ? "Business tax plans" : "Tax plans"}
            </h2>
            <div className="flex gap-2">
              {canCreate && ws && (
                <Button
                  variant="ghost"
                  icon={<Settings className="h-4 w-4" />}
                  onClick={() => {
                    setClientForm({
                      name: ws.name,
                      ignition_link: ws.ignition_link,
                      sharepoint_folder: ws.sharepoint_folder ?? "",
                    });
                    setSpCheck("");
                    setFormError("");
                    setSettingsOpen(true);
                  }}
                >
                  {ws.kind === "company"
                    ? "Company settings"
                    : "Family settings"}
                </Button>
              )}
              {canCreate && plans.length > 0 && (
                <Button
                  variant="secondary"
                  icon={<Plus className="h-4 w-4" />}
                  onClick={() => setOpen(true)}
                >
                  New plan
                </Button>
              )}
            </div>
          </div>
        )}
        {plans && plans.length === 0 && (
          <EmptyState
            icon={<CalendarRange className="h-8 w-8" />}
            title="No plans yet"
            description={
              ws?.kind === "company"
                ? "A business tax plan projects this company\u2019s return for one tax year. Each owning family\u2019s plan picks up its share."
                : "A plan covers one tax year. Setup walks you through people, companies, owners and QuickBooks."
            }
            action={
              canCreate && (
                <Button onClick={() => setOpen(true)}>Create a plan</Button>
              )
            }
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
                    <p className="text-lg font-semibold">
                      {p.tax_year} tax plan
                    </p>
                    <p className="text-sm text-slate-500">
                      Books through {dateOnly(p.ytd_period_end)},{" "}
                      {p.basis.toLowerCase()} basis
                    </p>
                  </div>
                  {s &&
                    (done ? (
                      <Badge tone="good">Draft ready</Badge>
                    ) : (
                      <Badge tone="brand">Next: {current?.label}</Badge>
                    ))}
                </div>
                <div className="mt-5">
                  {s ? (
                    <StepProgress steps={s.steps} />
                  ) : (
                    <div className="h-6" />
                  )}
                </div>
                <div className="mt-5 flex items-center justify-end gap-2">
                  {canCreate && (
                    <>
                      <Button
                        size="sm"
                        variant="ghost"
                        icon={<Pencil className="h-4 w-4" />}
                        onClick={() => {
                          setPlanForm({
                            ytd_period_end: p.ytd_period_end,
                            basis: p.basis,
                          });
                          setFormError("");
                          setEditPlan(p);
                        }}
                      >
                        Edit
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        icon={<Trash2 className="h-4 w-4" />}
                        aria-label={`Delete the ${p.tax_year} plan`}
                        onClick={() =>
                          setConfirmReq({
                            title: `Delete the ${p.tax_year} tax plan?`,
                            body: (
                              <p>
                                This removes the plan&apos;s books, committed
                                mappings, projections, overrides, calculations
                                and Draft PDFs. Entities and owners stay. This
                                can&apos;t be undone.
                              </p>
                            ),
                            typeToConfirm: String(p.tax_year),
                            run: async () => {
                              await del(`${base}/plans/${p.id}`);
                              toast.success(`${p.tax_year} plan deleted.`);
                              await load();
                            },
                          })
                        }
                      />
                    </>
                  )}
                  <ButtonLink
                    size="sm"
                    href={stepHref(tenantId, p.id, s?.current_step ?? "setup")}
                    icon={<ArrowRight className="h-4 w-4" />}
                  >
                    {done
                      ? "Open plan"
                      : `Continue: ${current?.label ?? "Setup"}`}
                  </ButtonLink>
                </div>
              </Card>
            );
          })}
        </div>
      </main>

      <ConfirmDialog request={confirmReq} onClose={() => setConfirmReq(null)} />

      <Modal
        open={editPlan !== null}
        onOpenChange={(o) => !o && setEditPlan(null)}
        title={`Edit the ${editPlan?.tax_year ?? ""} plan`}
        description="If you change the date or basis, load the books again for the new period."
        footer={
          <>
            <Button variant="secondary" onClick={() => setEditPlan(null)}>
              Cancel
            </Button>
            <Button type="submit" form="edit-plan" loading={saving}>
              Save changes
            </Button>
          </>
        }
      >
        <form
          id="edit-plan"
          onSubmit={savePlan}
          className="grid grid-cols-2 gap-4"
        >
          <Field
            label="Books through"
            htmlFor="eytd"
            hint="Must be a month end."
          >
            <Input
              id="eytd"
              type="date"
              required
              value={planForm.ytd_period_end}
              onChange={(e) =>
                setPlanForm({ ...planForm, ytd_period_end: e.target.value })
              }
            />
          </Field>
          <Field label="Basis" htmlFor="ebasis">
            <Select
              id="ebasis"
              value={planForm.basis}
              onChange={(e) =>
                setPlanForm({ ...planForm, basis: e.target.value })
              }
            >
              <option value="Accrual">Accrual</option>
              <option value="Cash">Cash</option>
            </Select>
          </Field>
          {formError && (
            <div className="col-span-2">
              <Alert tone="bad">{formError}</Alert>
            </div>
          )}
        </form>
      </Modal>

      <Modal
        open={settingsOpen}
        onOpenChange={setSettingsOpen}
        title={noun === "company" ? "Company settings" : "Family settings"}
        footer={
          <>
            {ws?.status === "archived" ? (
              <Button
                variant="secondary"
                icon={<ArchiveRestore className="h-4 w-4" />}
                className="mr-auto"
                onClick={() => void setArchived(false)}
              >
                Restore
              </Button>
            ) : (
              <Button
                variant="secondary"
                icon={<Archive className="h-4 w-4" />}
                className="mr-auto"
                onClick={() => void setArchived(true)}
              >
                Archive
              </Button>
            )}
            <Button variant="secondary" onClick={() => setSettingsOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" form="client-settings" loading={saving}>
              Save changes
            </Button>
          </>
        }
      >
        <form id="client-settings" onSubmit={saveClient} className="space-y-4">
          <Field label="Name" htmlFor="cn">
            <Input
              id="cn"
              required
              value={clientForm.name}
              onChange={(e) =>
                setClientForm({ ...clientForm, name: e.target.value })
              }
            />
          </Field>
          <Field label="Ignition link" htmlFor="cig" hint="Optional.">
            <Input
              id="cig"
              value={clientForm.ignition_link}
              onChange={(e) =>
                setClientForm({ ...clientForm, ignition_link: e.target.value })
              }
            />
          </Field>
          <Field
            label="SharePoint client folder"
            htmlFor="csp"
            hint="Path from the client files library root, for example Clients/Sample Family. Tax documents and prep binders are copied to {year}/Tax/Source Docs & Workpapers inside it."
          >
            <div className="flex gap-2">
              <Input
                id="csp"
                value={clientForm.sharepoint_folder}
                onChange={(e) =>
                  setClientForm({
                    ...clientForm,
                    sharepoint_folder: e.target.value,
                  })
                }
              />
              <Button
                type="button"
                variant="secondary"
                onClick={checkSharePoint}
                disabled={!ws?.sharepoint_folder}
              >
                Check
              </Button>
            </div>
          </Field>
          {spCheck && <p className="text-xs text-slate-600">{spCheck}</p>}
          <p className="text-xs text-slate-500">
            Archiving hides the client from the list. Nothing is deleted, and
            you can restore it at any time.
          </p>
          {formError && <Alert tone="bad">{formError}</Alert>}
        </form>
      </Modal>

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
        <form
          id="new-plan"
          onSubmit={create}
          className="grid grid-cols-2 gap-4"
        >
          <Field label="Tax year" htmlFor="ty">
            <Input
              id="ty"
              inputMode="numeric"
              required
              value={form.tax_year}
              onChange={(e) => setForm({ ...form, tax_year: e.target.value })}
            />
          </Field>
          <Field
            label="Books through"
            htmlFor="ytd"
            hint="Must be a month end."
          >
            <Input
              id="ytd"
              type="date"
              required
              value={form.ytd_period_end}
              onChange={(e) =>
                setForm({ ...form, ytd_period_end: e.target.value })
              }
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
