"use client";

import { Plus, Trash2, UserPlus } from "lucide-react";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import ClientHeader from "@/components/client/ClientHeader";
import {
  Alert,
  Badge,
  Button,
  Card,
  Field,
  GatedButton,
  Input,
  Modal,
  Select,
  Spinner,
} from "@/components/ui";
import { del, get, patch, post } from "@/lib/api";
import { friendly } from "@/lib/format";
import type { Member, Workspace } from "@/lib/types";

const ROLES: Record<string, string> = {
  partner: "Partner",
  manager: "Manager",
  preparer: "Preparer",
  viewer: "Viewer",
};

export default function TeamPage() {
  const { tenantId } = useParams<{ tenantId: string }>();
  const base = `/t/${tenantId}`;
  const [ws, setWs] = useState<Workspace | null>(null);
  const [rows, setRows] = useState<Member[] | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({
    email: "",
    display_name: "",
    plan_role: "preparer",
  });
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");

  const load = useCallback(async () => {
    try {
      const [w, m] = await Promise.all([
        get<Workspace>(base),
        get<Member[]>(`${base}/members`),
      ]);
      setWs(w);
      setRows(m.filter((x) => x.plan_role !== "client"));
    } catch (e) {
      setError(friendly(e));
    }
  }, [base]);
  useEffect(() => {
    void load();
  }, [load]);

  async function add(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setFormError("");
    try {
      await post(`${base}/members`, form);
      toast.success(`${form.email} added.`);
      setForm({ email: "", display_name: "", plan_role: "preparer" });
      setOpen(false);
      await load();
    } catch (err) {
      setFormError(friendly(err));
    } finally {
      setSaving(false);
    }
  }

  async function changeRole(m: Member, role: string) {
    try {
      await patch(`${base}/members/${m.id}`, { plan_role: role });
      toast.success(
        `${m.display_name || m.email} is now a ${ROLES[role] ?? role}.`,
      );
      await load();
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  async function remove(m: Member) {
    if (!confirm(`Remove ${m.email} from this team?`)) return;
    try {
      await del(`${base}/members/${m.id}`);
      toast.success(`${m.email} removed.`);
      await load();
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  const canManage = Boolean(ws?.can.manage_team);
  return (
    <>
      <ClientHeader tenantId={tenantId} name={ws?.name} />
      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        {error && <Alert tone="bad">{error}</Alert>}
        {!rows && !error && <Spinner />}
        {rows && (
          <Card
            title="Team"
            description="Partners and Admins can open every family, company and deal. Everyone else needs to be on this record's team. The family team also works on the family's companies; a deal team is separate."
            actions={
              <GatedButton
                size="sm"
                reason={
                  canManage
                    ? undefined
                    : "Only a Manager, Partner or Admin can change the team."
                }
                icon={<UserPlus className="h-4 w-4" />}
                onClick={() => setOpen(true)}
              >
                Add member
              </GatedButton>
            }
            padded={false}
          >
            <table className="table-base">
              <thead>
                <tr>
                  <th>Member</th>
                  <th>Role on this record</th>
                  <th>Status</th>
                  <th className="w-0">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((m) => (
                  <tr key={m.id}>
                    <td>
                      <p className="font-medium">{m.display_name || m.email}</p>
                      {m.display_name && (
                        <p className="text-xs text-slate-500">{m.email}</p>
                      )}
                    </td>
                    <td>
                      {canManage ? (
                        <Select
                          aria-label={`Role for ${m.email}`}
                          className="w-auto py-1 text-sm"
                          value={m.plan_role}
                          onChange={(e) => void changeRole(m, e.target.value)}
                        >
                          {Object.entries(ROLES).map(([v, l]) => (
                            <option key={v} value={v}>
                              {l}
                            </option>
                          ))}
                        </Select>
                      ) : (
                        (ROLES[m.plan_role] ?? m.plan_role)
                      )}
                    </td>
                    <td>
                      {m.linked ? (
                        <Badge tone="good">Active</Badge>
                      ) : (
                        <Badge>Invited, not signed in</Badge>
                      )}
                    </td>
                    <td>
                      {canManage && (
                        <Button
                          variant="ghost"
                          size="sm"
                          aria-label={`Remove ${m.email}`}
                          onClick={() => void remove(m)}
                        >
                          <Trash2 className="h-4 w-4" />
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
                {rows.length === 0 && (
                  <tr>
                    <td
                      colSpan={4}
                      className="py-6 text-center text-sm text-slate-500"
                    >
                      No team members yet.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </Card>
        )}
      </main>
      <Modal
        open={open}
        onOpenChange={setOpen}
        title="Add team member"
        description="They get access the next time they sign in with this email."
        footer={
          <>
            <Button variant="secondary" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              form="f-member"
              loading={saving}
              icon={<Plus className="h-4 w-4" />}
            >
              Add member
            </Button>
          </>
        }
      >
        <form id="f-member" onSubmit={add} className="space-y-4">
          <Field label="Work email" htmlFor="me">
            <Input
              id="me"
              type="email"
              autoFocus
              required
              value={form.email}
              onChange={(e) => setForm({ ...form, email: e.target.value })}
            />
          </Field>
          <Field label="Name" htmlFor="mn">
            <Input
              id="mn"
              value={form.display_name}
              onChange={(e) =>
                setForm({ ...form, display_name: e.target.value })
              }
            />
          </Field>
          <Field
            label="Role on this record"
            htmlFor="mr"
            hint="Preparers can edit plan data. Viewers can only read."
          >
            <Select
              id="mr"
              value={form.plan_role}
              onChange={(e) => setForm({ ...form, plan_role: e.target.value })}
            >
              {Object.entries(ROLES).map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </Select>
          </Field>
          {formError && <Alert tone="bad">{formError}</Alert>}
        </form>
      </Modal>
    </>
  );
}
