"use client";

import { Eye, EyeOff, UserPlus } from "lucide-react";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import ClientHeader from "@/components/client/ClientHeader";
import CommentThread from "@/components/portal/CommentThread";
import {
  Alert,
  Badge,
  Button,
  Card,
  Field,
  Input,
  Spinner,
} from "@/components/ui";
import { del, get, post } from "@/lib/api";
import { dateOnly, friendly } from "@/lib/format";
import type { PortalComment } from "@/lib/portal";
import type { Member, Workspace } from "@/lib/types";

type Deliv = {
  id: string;
  version: number;
  status: string;
  created_at: string;
  shared_at: string | null;
};
type PlanRow = { id: string; tax_year: number; status: string };

export default function ClientPortalAdmin() {
  const { tenantId } = useParams<{ tenantId: string }>();
  const base = `/t/${tenantId}`;
  const [ws, setWs] = useState<Workspace | null>(null);
  const [members, setMembers] = useState<Member[]>([]);
  const [sections, setSections] = useState<Record<string, string>>({});
  const [comments, setComments] = useState<PortalComment[]>([]);
  const [plans, setPlans] = useState<(PlanRow & { delivs: Deliv[] })[]>([]);
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [w, m, c] = await Promise.all([
        get<Workspace>(base),
        get<Member[]>(`${base}/members`),
        get<{ sections: Record<string, string>; comments: PortalComment[] }>(
          `${base}/client-comments`,
        ),
      ]);
      setWs(w);
      setMembers(m.filter((x) => x.plan_role === "client"));
      setSections(c.sections);
      setComments(c.comments);
      if (w.kind !== "deal") {
        const ps = await get<PlanRow[]>(`${base}/plans`);
        setPlans(
          await Promise.all(
            ps.map(async (p) => ({
              ...p,
              delivs: await get<Deliv[]>(`${base}/plans/${p.id}/deliverables`),
            })),
          ),
        );
      }
    } catch (e) {
      setError(friendly(e));
    } finally {
      setLoaded(true);
    }
  }, [base]);

  useEffect(() => {
    void load();
  }, [load]);

  async function addClient() {
    setBusy(true);
    try {
      const m = await post<Member>(`${base}/members`, {
        email,
        display_name: name,
        plan_role: "client",
      });
      setMembers((x) => [...x, m]);
      setEmail("");
      setName("");
      toast.success("Client access added");
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy(false);
    }
  }

  async function removeClient(m: Member) {
    try {
      await del(`${base}/members/${m.id}`);
      setMembers((x) => x.filter((y) => y.id !== m.id));
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  async function share(planId: string, d: Deliv, shared: boolean) {
    try {
      await post(`${base}/deliverables/${d.id}/share`, { shared });
      setPlans((ps) =>
        ps.map((p) =>
          p.id !== planId
            ? p
            : {
                ...p,
                delivs: p.delivs.map((x) =>
                  x.id === d.id
                    ? {
                        ...x,
                        shared_at: shared ? new Date().toISOString() : null,
                      }
                    : x,
                ),
              },
        ),
      );
      toast.success(shared ? "Shared with the client" : "No longer shared");
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  const added = (c: PortalComment) =>
    setComments((cs) =>
      cs.some((x) => x.id === c.id)
        ? cs.map((x) => (x.id === c.id ? c : x))
        : [...cs, c],
    );

  const threads = [
    ...new Set(["general", ...comments.map((c) => c.section)]),
  ].filter((s) => sections[s]);
  const open = comments.filter(
    (c) => c.author_kind === "client" && !c.resolved,
  ).length;

  return (
    <>
      <ClientHeader tenantId={tenantId} name={ws?.name} />
      <main className="mx-auto max-w-6xl space-y-6 px-4 py-6 sm:px-6">
        {error && <Alert tone="bad">{error}</Alert>}
        {!loaded && <Spinner />}
        {loaded && (
          <>
            <Card
              title="Client access"
              description="Clients sign in with their own email and see only this record's shared plans, return checklists, deal requests and messages."
            >
              {members.length === 0 ? (
                <p className="text-sm text-slate-500">No client access yet.</p>
              ) : (
                <ul className="mb-4 divide-y divide-slate-100 rounded-md border border-slate-200">
                  {members.map((m) => (
                    <li
                      key={m.id}
                      className="flex items-center gap-3 px-4 py-2 text-sm"
                    >
                      <span className="flex-1">
                        {m.display_name || m.email}
                        <span className="ml-2 text-xs text-slate-500">
                          {m.email}
                        </span>
                      </span>
                      <Badge tone={m.linked ? "good" : "neutral"}>
                        {m.linked ? "Signed in" : "Invited"}
                      </Badge>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => removeClient(m)}
                      >
                        Remove
                      </Button>
                    </li>
                  ))}
                </ul>
              )}
              <div className="mt-3 grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
                <Field label="Client email">
                  <Input
                    type="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                  />
                </Field>
                <Field label="Name">
                  <Input
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                  />
                </Field>
                <Button
                  icon={<UserPlus className="h-4 w-4" />}
                  loading={busy}
                  disabled={!email.includes("@")}
                  onClick={addClient}
                >
                  Add client
                </Button>
              </div>
              <p className="mt-2 text-xs text-slate-500">
                A client outside the firm also needs a guest account in Entra ID
                before they can sign in.
              </p>
            </Card>

            {ws?.kind !== "deal" && (
              <Card
                title="Shared tax plans"
                description="Clients see a plan's PDF and headline numbers only after a Manager or Partner shares it. Share only reviewed versions."
              >
                {plans.every((p) => p.delivs.length === 0) ? (
                  <p className="text-sm text-slate-500">
                    No plan PDFs yet. Build one from the plan&apos;s Deliverable
                    step.
                  </p>
                ) : (
                  <ul className="divide-y divide-slate-100 rounded-md border border-slate-200">
                    {plans.flatMap((p) =>
                      p.delivs
                        .filter((d) => d.status === "ready")
                        .map((d) => (
                          <li
                            key={d.id}
                            className="flex items-center gap-3 px-4 py-2 text-sm"
                          >
                            <span className="flex-1">
                              {p.tax_year} tax plan, version {d.version}
                              <span className="ml-2 text-xs text-slate-500">
                                built {dateOnly(d.created_at)}
                              </span>
                            </span>
                            {d.shared_at ? (
                              <Badge tone="good">
                                Shared {dateOnly(d.shared_at)}
                              </Badge>
                            ) : (
                              <Badge tone="neutral">Not shared</Badge>
                            )}
                            <Button
                              size="sm"
                              variant="secondary"
                              icon={
                                d.shared_at ? (
                                  <EyeOff className="h-4 w-4" />
                                ) : (
                                  <Eye className="h-4 w-4" />
                                )
                              }
                              onClick={() => share(p.id, d, !d.shared_at)}
                            >
                              {d.shared_at ? "Stop sharing" : "Share"}
                            </Button>
                          </li>
                        )),
                    )}
                  </ul>
                )}
              </Card>
            )}

            <Card
              title="Client messages"
              description={
                open
                  ? `${open} open from the client.`
                  : "Replies here show in the client's portal."
              }
            >
              <div className="space-y-6">
                {threads.map((s) => (
                  <div key={s}>
                    <p className="text-sm font-medium">{sections[s]}</p>
                    <CommentThread
                      section={s}
                      comments={comments}
                      postPath={`${base}/client-comments`}
                      resolvePath={(id) => `${base}/client-comments/${id}`}
                      onAdded={added}
                      placeholder="Reply to the client"
                    />
                  </div>
                ))}
              </div>
            </Card>
          </>
        )}
      </main>
    </>
  );
}
