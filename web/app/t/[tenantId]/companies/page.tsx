"use client";

import { Building2, ChevronRight, Link2, Plus } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import ClientHeader from "@/components/client/ClientHeader";
import {
  Alert,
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
import { RETURN_FORMS, friendly, pct } from "@/lib/format";
import type { HomeData, Workspace } from "@/lib/types";

type Owned = {
  id: string;
  name: string;
  entity_id: string | null;
  return_form: string | null;
  pct: string | null;
};

export default function FamilyCompanies() {
  const { tenantId } = useParams<{ tenantId: string }>();
  const base = `/t/${tenantId}`;
  const [ws, setWs] = useState<Workspace | null>(null);
  const [rows, setRows] = useState<Owned[] | null>(null);
  const [all, setAll] = useState<HomeData | null>(null);
  const [error, setError] = useState("");
  const [mode, setMode] = useState<"" | "new" | "link">("");
  const [form, setForm] = useState({
    legal_name: "",
    return_form: "1120-S",
    company_id: "",
  });
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");

  const load = useCallback(async () => {
    try {
      const [w, c, h] = await Promise.all([
        get<Workspace>(base),
        get<Owned[]>(`${base}/companies`),
        get<HomeData>("/home"),
      ]);
      setWs(w);
      setRows(c);
      setAll(h);
    } catch (e) {
      setError(friendly(e));
    }
  }, [base]);
  useEffect(() => {
    void load();
  }, [load]);
  const linkable = useMemo(
    () =>
      (all?.companies ?? []).filter(
        (c) => !(rows ?? []).some((r) => r.id === c.id),
      ),
    [all, rows],
  );
  const canEdit = Boolean(ws?.can.create_workspace);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setFormError("");
    try {
      if (mode === "new") {
        await post(`${base}/entities`, {
          legal_name: form.legal_name,
          return_form: form.return_form,
          fye_month: 12,
        });
        toast.success(
          "Company added. Set this family's ownership on the Structure tab.",
        );
      } else {
        await post(`${base}/companies`, { company_id: form.company_id });
        toast.success(
          "Company linked. Set this family's ownership on the Structure tab.",
        );
      }
      setMode("");
      setForm({ legal_name: "", return_form: "1120-S", company_id: "" });
      await load();
    } catch (err) {
      setFormError(friendly(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <ClientHeader tenantId={tenantId} name={ws?.name} />
      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        {error && <Alert tone="bad">{error}</Alert>}
        {!rows && !error && <Spinner />}
        {rows && (
          <Card
            title="Companies this family owns"
            description="Each company is its own record with its books, close and business tax plans. This family's team works on them too."
            actions={
              canEdit && (
                <>
                  <Button
                    variant="secondary"
                    icon={<Link2 className="h-4 w-4" />}
                    onClick={() => setMode("link")}
                  >
                    Link existing company
                  </Button>
                  <Button
                    icon={<Plus className="h-4 w-4" />}
                    onClick={() => setMode("new")}
                  >
                    Add company
                  </Button>
                </>
              )
            }
            padded={false}
          >
            {rows.length === 0 ? (
              <div className="p-5">
                <EmptyState
                  icon={<Building2 className="h-8 w-8" />}
                  title="No companies yet"
                  description="Add the companies this family owns, or link one the firm already serves."
                />
              </div>
            ) : (
              <ul className="divide-y divide-slate-100">
                {rows.map((c) => (
                  <li key={c.id}>
                    <Link
                      href={`/t/${c.id}/finance`}
                      className="flex items-center gap-4 px-5 py-4 hover:bg-slate-50"
                    >
                      <Building2
                        className="h-4 w-4 text-slate-400"
                        aria-hidden
                      />
                      <div className="min-w-0 flex-1">
                        <p className="truncate font-medium">{c.name}</p>
                        <p className="text-xs text-slate-500">
                          {RETURN_FORMS.find((r) => r.value === c.return_form)
                            ?.label ??
                            c.return_form ??
                            ""}
                          {c.pct
                            ? ` · this family's people own ${pct(c.pct)} directly`
                            : ""}
                        </p>
                      </div>
                      <ChevronRight
                        className="h-4 w-4 text-slate-400"
                        aria-hidden
                      />
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        )}
      </main>
      <Modal
        open={mode !== ""}
        onOpenChange={(o) => !o && setMode("")}
        title={mode === "new" ? "Add company" : "Link existing company"}
        description={
          mode === "new"
            ? "Creates a company record linked to this family."
            : "Use this when a company is owned by more than one family. You need Manager or Partner on the company."
        }
        footer={
          <>
            <Button variant="secondary" onClick={() => setMode("")}>
              Cancel
            </Button>
            <Button type="submit" form="co-form" loading={saving}>
              {mode === "new" ? "Add company" : "Link company"}
            </Button>
          </>
        }
      >
        <form id="co-form" onSubmit={submit} className="space-y-4">
          {mode === "new" ? (
            <>
              <Field label="Legal name" htmlFor="ln">
                <Input
                  id="ln"
                  required
                  value={form.legal_name}
                  onChange={(e) =>
                    setForm({ ...form, legal_name: e.target.value })
                  }
                />
              </Field>
              <Field label="Return" htmlFor="rf">
                <Select
                  id="rf"
                  value={form.return_form}
                  onChange={(e) =>
                    setForm({ ...form, return_form: e.target.value })
                  }
                >
                  {RETURN_FORMS.map((r) => (
                    <option key={r.value} value={r.value}>
                      {r.label}
                    </option>
                  ))}
                </Select>
              </Field>
            </>
          ) : (
            <Field label="Company" htmlFor="cid">
              <Select
                id="cid"
                required
                value={form.company_id}
                onChange={(e) =>
                  setForm({ ...form, company_id: e.target.value })
                }
              >
                <option value="">Choose a company</option>
                {linkable.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          {formError && <Alert tone="bad">{formError}</Alert>}
        </form>
      </Modal>
    </>
  );
}
