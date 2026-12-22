"use client";

import { ListPlus, Plus, Trash2 } from "lucide-react";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import ClientHeader from "@/components/client/ClientHeader";
import { useDeal } from "@/components/deal/useDeal";
import {
  Alert,
  Button,
  Card,
  Field,
  Input,
  Modal,
  Select,
  Spinner,
  Stat,
} from "@/components/ui";
import { del, get, patch, post } from "@/lib/api";
import { friendly } from "@/lib/format";

type Req = {
  id: string;
  category: string;
  request: string;
  owner: string;
  status: "requested" | "received" | "reviewed" | "na";
  due_date: string | null;
  notes: string;
  updated_by: string;
};
type ReqList = {
  requests: Req[];
  counts: Record<string, number>;
  categories: string[];
};
const STATUS: Record<Req["status"], string> = {
  requested: "Requested",
  received: "Received",
  reviewed: "Reviewed",
  na: "Not applicable",
};

export default function Diligence() {
  const { tenantId } = useParams<{ tenantId: string }>();
  const { base, ws, error, canEdit } = useDeal(tenantId);
  const [data, setData] = useState<ReqList | null>(null);
  const [filter, setFilter] = useState("open");
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({
    category: "Financial",
    request: "",
    owner: "",
    due_date: "",
  });
  const load = useCallback(async () => {
    try {
      setData(await get<ReqList>(`${base}/deal/requests`));
    } catch (e) {
      toast.error(friendly(e));
    }
  }, [base]);
  useEffect(() => {
    void load();
  }, [load]);
  const shown = useMemo(
    () =>
      (data?.requests ?? []).filter((r) =>
        filter === "all"
          ? true
          : filter === "open"
            ? r.status === "requested" || r.status === "received"
            : r.status === filter,
      ),
    [data, filter],
  );
  async function update(r: Req, body: Partial<Req>) {
    try {
      await patch(`${base}/deal/requests/${r.id}`, body);
      await load();
    } catch (e) {
      toast.error(friendly(e));
    }
  }
  async function add(e: React.FormEvent) {
    e.preventDefault();
    try {
      await post(`${base}/deal/requests`, {
        ...form,
        due_date: form.due_date || null,
      });
      setOpen(false);
      setForm({ ...form, request: "" });
      await load();
    } catch (err) {
      toast.error(friendly(err));
    }
  }
  const total = data?.requests.length ?? 0;
  return (
    <>
      <ClientHeader tenantId={tenantId} name={ws?.name} />
      <main className="mx-auto max-w-6xl space-y-6 px-4 py-8 sm:px-6">
        {error && <Alert tone="bad">{error}</Alert>}
        {!data && !error && <Spinner />}
        {data && (
          <>
            <div className="grid gap-4 sm:grid-cols-4">
              <Stat label="Requests" value={total} />
              <Stat label="Waiting" value={data.counts.requested ?? 0} />
              <Stat
                label="Received, to review"
                value={data.counts.received ?? 0}
              />
              <Stat
                label="Reviewed"
                value={data.counts.reviewed ?? 0}
                emphasis
              />
            </div>
            <Card
              title="Diligence request list"
              actions={
                <>
                  <Select
                    aria-label="Filter"
                    className="w-44"
                    value={filter}
                    onChange={(e) => setFilter(e.target.value)}
                  >
                    <option value="open">Open</option>
                    <option value="requested">Requested</option>
                    <option value="received">Received</option>
                    <option value="reviewed">Reviewed</option>
                    <option value="na">Not applicable</option>
                    <option value="all">All</option>
                  </Select>
                  {canEdit && (
                    <>
                      <Button
                        size="sm"
                        variant="secondary"
                        icon={<ListPlus className="h-4 w-4" />}
                        onClick={() =>
                          void post(`${base}/deal/requests/defaults`).then(load)
                        }
                      >
                        Add standard list
                      </Button>
                      <Button
                        size="sm"
                        icon={<Plus className="h-4 w-4" />}
                        onClick={() => setOpen(true)}
                      >
                        Request
                      </Button>
                    </>
                  )}
                </>
              }
              padded={false}
            >
              <table className="w-full text-sm">
                <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
                  <tr>
                    <th className="px-5 py-2">Category</th>
                    <th className="px-3 py-2">Request</th>
                    <th className="px-3 py-2">Owner</th>
                    <th className="px-3 py-2">Due</th>
                    <th className="px-3 py-2">Status</th>
                    <th className="w-10" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {shown.map((r) => (
                    <tr key={r.id}>
                      <td className="px-5 py-2 text-slate-600">{r.category}</td>
                      <td className="px-3 py-2">{r.request}</td>
                      <td className="px-3 py-2">
                        <Input
                          aria-label="Owner"
                          className="h-8 w-36"
                          disabled={!canEdit}
                          defaultValue={r.owner}
                          onBlur={(e) =>
                            e.target.value !== r.owner &&
                            void update(r, { owner: e.target.value })
                          }
                        />
                      </td>
                      <td className="px-3 py-2">
                        <Input
                          aria-label="Due date"
                          type="date"
                          className="h-8 w-36"
                          disabled={!canEdit}
                          defaultValue={r.due_date ?? ""}
                          onBlur={(e) =>
                            (e.target.value || null) !== r.due_date &&
                            void update(r, { due_date: e.target.value || null })
                          }
                        />
                      </td>
                      <td className="px-3 py-2">
                        <Select
                          aria-label="Status"
                          className="h-8 w-40"
                          disabled={!canEdit}
                          value={r.status}
                          onChange={(e) =>
                            void update(r, {
                              status: e.target.value as Req["status"],
                            })
                          }
                        >
                          {Object.entries(STATUS).map(([k, v]) => (
                            <option key={k} value={k}>
                              {v}
                            </option>
                          ))}
                        </Select>
                      </td>
                      <td className="px-2">
                        {canEdit && (
                          <button
                            aria-label="Delete request"
                            className="text-slate-400 hover:text-rose-600"
                            onClick={() =>
                              void del(`${base}/deal/requests/${r.id}`).then(
                                load,
                              )
                            }
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                  {shown.length === 0 && (
                    <tr>
                      <td colSpan={6} className="px-5 py-4 text-slate-500">
                        {total === 0
                          ? "No requests yet. Add the standard list to start."
                          : "Nothing in this view."}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </Card>
          </>
        )}
      </main>
      <Modal
        open={open}
        onOpenChange={setOpen}
        title="New request"
        footer={
          <>
            <Button variant="secondary" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" form="req-form">
              Add
            </Button>
          </>
        }
      >
        <form id="req-form" onSubmit={add} className="space-y-3">
          <Field label="Category" htmlFor="rc">
            <Select
              id="rc"
              value={form.category}
              onChange={(e) => setForm({ ...form, category: e.target.value })}
            >
              {(data?.categories ?? []).map((c) => (
                <option key={c}>{c}</option>
              ))}
            </Select>
          </Field>
          <Field label="Request" htmlFor="rr">
            <Input
              id="rr"
              required
              value={form.request}
              onChange={(e) => setForm({ ...form, request: e.target.value })}
            />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Owner" htmlFor="ro">
              <Input
                id="ro"
                value={form.owner}
                onChange={(e) => setForm({ ...form, owner: e.target.value })}
              />
            </Field>
            <Field label="Due" htmlFor="rd">
              <Input
                id="rd"
                type="date"
                value={form.due_date}
                onChange={(e) => setForm({ ...form, due_date: e.target.value })}
              />
            </Field>
          </div>
        </form>
      </Modal>
    </>
  );
}
