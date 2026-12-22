"use client";

import { Archive, Users, ChevronRight, Plus, Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { useMe } from "@/components/AppShell";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  Field,
  Input,
  Modal,
  PageHeader,
  Spinner,
} from "@/components/ui";
import { get, post } from "@/lib/api";
import { dateOnly, friendly } from "@/lib/format";
import type { Tenant } from "@/lib/types";

export default function Families() {
  const me = useMe();
  const router = useRouter();
  const [rows, setRows] = useState<Tenant[] | null>(null);
  const [q, setQ] = useState("");
  const [showArchived, setShowArchived] = useState(false);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ name: "", ignition_link: "" });
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");

  useEffect(() => {
    get<Tenant[]>("/tenants")
      .then((t) => setRows(t.filter((x) => x.kind === "family")))
      .catch((e: unknown) => setError(friendly(e)));
  }, []);
  const canCreate = Boolean(me?.permissions.includes("create_workspace"));
  const shown = useMemo(
    () =>
      (rows ?? []).filter(
        (r) =>
          (showArchived || r.status !== "archived") &&
          r.name.toLowerCase().includes(q.trim().toLowerCase()),
      ),
    [rows, q, showArchived],
  );
  const archivedCount = (rows ?? []).filter(
    (r) => r.status === "archived",
  ).length;

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setFormError("");
    try {
      const t = await post<Tenant>("/tenants", form);
      router.push(`/t/${t.id}`);
    } catch (err) {
      setFormError(friendly(err));
      setSaving(false);
    }
  }

  return (
    <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <PageHeader
        title="Families"
        description="Personal finance and tax planning. Each family has its own team, people, ownership chart and plans."
        actions={
          canCreate && (
            <Button
              icon={<Plus className="h-4 w-4" />}
              onClick={() => setOpen(true)}
            >
              New family
            </Button>
          )
        }
      />
      {error && <Alert tone="bad">{error}</Alert>}
      {!rows && !error && <Spinner />}
      {rows && rows.length === 0 && (
        <EmptyState
          icon={<Users className="h-8 w-8" />}
          title="No families yet"
          description={
            canCreate
              ? "Create a family to start a tax plan."
              : "You are not on any family's team yet. Ask a Manager or Partner to add you."
          }
          action={
            canCreate && (
              <Button onClick={() => setOpen(true)}>New family</Button>
            )
          }
        />
      )}
      {rows && rows.length > 0 && (
        <Card padded={false}>
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 p-3">
            <div className="relative w-full max-w-sm">
              <Search
                className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400"
                aria-hidden
              />
              <Input
                aria-label="Search families"
                placeholder="Search families"
                className="pl-9"
                value={q}
                onChange={(e) => setQ(e.target.value)}
              />
            </div>
            {archivedCount > 0 && (
              <Button
                variant="ghost"
                size="sm"
                icon={<Archive className="h-4 w-4" />}
                onClick={() => setShowArchived(!showArchived)}
              >
                {showArchived
                  ? "Hide archived"
                  : `Show archived (${archivedCount})`}
              </Button>
            )}
          </div>
          <ul className="divide-y divide-slate-100">
            {shown.map((t) => (
              <li key={t.id}>
                <Link
                  href={`/t/${t.id}`}
                  className="flex items-center gap-4 px-5 py-4 hover:bg-slate-50 focus-visible:bg-slate-50"
                >
                  <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-500">
                    <Users className="h-4 w-4" aria-hidden />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="flex items-center gap-2 truncate font-medium text-slate-900">
                      {t.name}
                      {t.status === "archived" && <Badge>Archived</Badge>}
                    </p>
                    <p className="text-xs text-slate-500">
                      Created {dateOnly(t.created_at)}
                    </p>
                  </div>
                  <ChevronRight
                    className="h-4 w-4 text-slate-400"
                    aria-hidden
                  />
                </Link>
              </li>
            ))}
            {shown.length === 0 && (
              <li className="px-5 py-6 text-sm text-slate-500">
                No families match “{q}”.
              </li>
            )}
          </ul>
        </Card>
      )}

      <Modal
        open={open}
        onOpenChange={setOpen}
        title="New family"
        description="You will be added to the team as the manager."
        footer={
          <>
            <Button variant="secondary" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" form="new-family" loading={saving}>
              Create family
            </Button>
          </>
        }
      >
        <form id="new-family" onSubmit={create} className="space-y-4">
          <Field label="Family name" htmlFor="name">
            <Input
              id="name"
              autoFocus
              required
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              placeholder="Sample Family"
            />
          </Field>
          <Field
            label="Ignition link"
            htmlFor="ign"
            hint="Optional. Paste the family's Ignition URL."
          >
            <Input
              id="ign"
              value={form.ignition_link}
              onChange={(e) =>
                setForm({ ...form, ignition_link: e.target.value })
              }
            />
          </Field>
          {formError && <Alert tone="bad">{formError}</Alert>}
        </form>
      </Modal>
    </main>
  );
}
