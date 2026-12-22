"use client";

import { Briefcase, ChevronRight, Plus } from "lucide-react";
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
  Select,
  Spinner,
  Tabs,
} from "@/components/ui";
import { get, post } from "@/lib/api";
import { RETURN_FORMS, friendly } from "@/lib/format";
import { DEAL_STAGE_LABELS, SIDE_LABEL } from "@/lib/records";
import type { Deal, HomeData } from "@/lib/types";

type Filter = "active" | "closed" | "all";

export default function Deals() {
  const me = useMe();
  const router = useRouter();
  const [data, setData] = useState<HomeData | null>(null);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState<Filter>("active");
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");
  const [form, setForm] = useState({
    name: "",
    side: "sell" as "buy" | "sell",
    family_id: "",
    company_id: "",
    target_mode: "existing" as "existing" | "new",
    target_company_id: "",
    new_target_name: "",
    new_target_form: "1120-S",
  });
  useEffect(() => {
    get<HomeData>("/home")
      .then(setData)
      .catch((e: unknown) => setError(friendly(e)));
  }, []);
  const canCreate = Boolean(me?.permissions.includes("create_workspace"));
  const shown = useMemo(
    () =>
      (data?.deals ?? []).filter((d) =>
        filter === "all"
          ? true
          : filter === "active"
            ? (d.deal_status ?? "active") === "active"
            : d.deal_status !== "active",
      ),
    [data, filter],
  );
  const familyCompanies = useMemo(() => {
    const fam = data?.families.find((f) => f.id === form.family_id);
    return (data?.companies ?? []).filter((c) => fam?.companies.includes(c.id));
  }, [data, form.family_id]);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setFormError("");
    const body: Record<string, unknown> = {
      name: form.name,
      side: form.side,
      family_ids: form.family_id ? [form.family_id] : [],
      company_ids:
        form.side === "buy" && form.company_id ? [form.company_id] : [],
    };
    if (form.side === "sell" || form.target_mode === "existing") {
      if (form.target_company_id)
        body.target_company_id = form.target_company_id;
    } else if (form.new_target_name.trim()) {
      body.new_target = {
        name: form.new_target_name,
        return_form: form.new_target_form,
      };
    }
    try {
      const d = await post<Deal>("/deals", body);
      router.push(`/t/${d.id}/deal`);
    } catch (err) {
      setFormError(friendly(err));
      setSaving(false);
    }
  }

  return (
    <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <PageHeader
        title="Deals"
        description="Buyside and sellside transactions: structuring, QofE, NWC, terms, diligence and valuation. Each deal is visible only to its deal team."
        actions={
          canCreate && (
            <Button
              icon={<Plus className="h-4 w-4" />}
              onClick={() => setOpen(true)}
            >
              New deal
            </Button>
          )
        }
      />
      {error && <Alert tone="bad">{error}</Alert>}
      {!data && !error && <Spinner />}
      {data && (
        <>
          <Tabs<Filter>
            value={filter}
            onChange={setFilter}
            items={[
              { value: "active", label: "Active" },
              { value: "closed", label: "Closed or terminated" },
              { value: "all", label: "All" },
            ]}
          />
          {shown.length === 0 ? (
            <EmptyState
              icon={<Briefcase className="h-8 w-8" />}
              title="No deals here"
              description="Deals you are on appear here. Start one with New deal."
            />
          ) : (
            <Card padded={false}>
              <ul className="divide-y divide-slate-100">
                {shown.map((d) => (
                  <li key={d.id}>
                    <Link
                      href={`/t/${d.id}/deal`}
                      className="flex items-center gap-4 px-5 py-4 hover:bg-slate-50"
                    >
                      <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-500">
                        <Briefcase className="h-4 w-4" aria-hidden />
                      </span>
                      <div className="min-w-0 flex-1">
                        <p className="truncate font-medium text-slate-900">
                          {d.name}
                        </p>
                        <p className="text-xs text-slate-500">
                          {d.side ? SIDE_LABEL[d.side] : ""} ·{" "}
                          {DEAL_STAGE_LABELS[d.stage ?? ""] ?? d.stage}
                        </p>
                      </div>
                      {d.deal_status && d.deal_status !== "active" && (
                        <Badge>
                          {d.deal_status === "closed" ? "Closed" : "Terminated"}
                        </Badge>
                      )}
                      <ChevronRight
                        className="h-4 w-4 text-slate-400"
                        aria-hidden
                      />
                    </Link>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </>
      )}

      <Modal
        open={open}
        onOpenChange={setOpen}
        title="New deal"
        description="You will be added to the deal team. Linking a family or company lets the deal team read it; you need Manager or Partner on it."
        footer={
          <>
            <Button variant="secondary" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" form="new-deal" loading={saving}>
              Create deal
            </Button>
          </>
        }
      >
        <form id="new-deal" onSubmit={create} className="space-y-4">
          <Field
            label="Deal name"
            htmlFor="dname"
            hint="A code name keeps the target confidential."
          >
            <Input
              id="dname"
              required
              autoFocus
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              placeholder="Project Sample"
            />
          </Field>
          <Field label="Side" htmlFor="side">
            <Select
              id="side"
              value={form.side}
              onChange={(e) =>
                setForm({
                  ...form,
                  side: e.target.value as "buy" | "sell",
                  target_company_id: "",
                })
              }
            >
              <option value="sell">Sellside: our client is selling</option>
              <option value="buy">Buyside: our client is buying</option>
            </Select>
          </Field>
          <Field
            label={form.side === "sell" ? "Selling family" : "Buying family"}
            htmlFor="fam"
          >
            <Select
              id="fam"
              value={form.family_id}
              onChange={(e) =>
                setForm({
                  ...form,
                  family_id: e.target.value,
                  target_company_id: "",
                })
              }
            >
              <option value="">None</option>
              {data?.families.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.name}
                </option>
              ))}
            </Select>
          </Field>
          {form.side === "sell" ? (
            <Field label="Company being sold" htmlFor="tgt">
              <Select
                id="tgt"
                value={form.target_company_id}
                onChange={(e) =>
                  setForm({ ...form, target_company_id: e.target.value })
                }
              >
                <option value="">Choose later</option>
                {(form.family_id
                  ? familyCompanies
                  : (data?.companies ?? [])
                ).map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </Select>
            </Field>
          ) : (
            <>
              <Field
                label="Buying company"
                htmlFor="buyco"
                hint="Optional. The company acquiring, if not the family directly."
              >
                <Select
                  id="buyco"
                  value={form.company_id}
                  onChange={(e) =>
                    setForm({ ...form, company_id: e.target.value })
                  }
                >
                  <option value="">None</option>
                  {(form.family_id
                    ? familyCompanies
                    : (data?.companies ?? [])
                  ).map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Target" htmlFor="tmode">
                <Select
                  id="tmode"
                  value={form.target_mode}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      target_mode: e.target.value as "existing" | "new",
                    })
                  }
                >
                  <option value="new">
                    A new company (kept inside this deal)
                  </option>
                  <option value="existing">
                    A company the firm already serves
                  </option>
                </Select>
              </Field>
              {form.target_mode === "new" ? (
                <div className="grid grid-cols-2 gap-3">
                  <Field label="Target name" htmlFor="tname">
                    <Input
                      id="tname"
                      value={form.new_target_name}
                      onChange={(e) =>
                        setForm({ ...form, new_target_name: e.target.value })
                      }
                    />
                  </Field>
                  <Field label="Return" htmlFor="tform">
                    <Select
                      id="tform"
                      value={form.new_target_form}
                      onChange={(e) =>
                        setForm({ ...form, new_target_form: e.target.value })
                      }
                    >
                      {RETURN_FORMS.map((r) => (
                        <option key={r.value} value={r.value}>
                          {r.label}
                        </option>
                      ))}
                    </Select>
                  </Field>
                </div>
              ) : (
                <Field label="Target company" htmlFor="tgt2">
                  <Select
                    id="tgt2"
                    value={form.target_company_id}
                    onChange={(e) =>
                      setForm({ ...form, target_company_id: e.target.value })
                    }
                  >
                    <option value="">Choose later</option>
                    {(data?.companies ?? []).map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </Select>
                </Field>
              )}
            </>
          )}
          {formError && <Alert tone="bad">{formError}</Alert>}
        </form>
      </Modal>
    </main>
  );
}
