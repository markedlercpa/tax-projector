"use client";

import { ChevronRight, Download, FileText } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import CommentThread from "@/components/portal/CommentThread";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  Spinner,
  Stat,
  Tabs,
} from "@/components/ui";
import { download, get } from "@/lib/api";
import { dateOnly, friendly, usd } from "@/lib/format";
import {
  DOC_STATUS,
  RETURN_STATUS,
  type PortalComment,
  type PortalRecord,
} from "@/lib/portal";
import { DEAL_STAGE_LABELS } from "@/lib/records";

type Tab = "plans" | "returns" | "deal" | "messages";

export default function PortalRecordPage() {
  const { recordId } = useParams<{ recordId: string }>();
  const base = `/portal/r/${recordId}`;
  const [rec, setRec] = useState<PortalRecord | null>(null);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<Tab | null>(null);

  useEffect(() => {
    get<PortalRecord>(base)
      .then((r) => {
        setRec(r);
        setTab(r.kind === "deal" ? "deal" : "plans");
      })
      .catch((e: unknown) => setError(friendly(e)));
  }, [base]);

  const added = useCallback((c: PortalComment) => {
    setRec((r) =>
      r
        ? {
            ...r,
            comments: r.comments.some((x) => x.id === c.id)
              ? r.comments.map((x) => (x.id === c.id ? c : x))
              : [...r.comments, c],
          }
        : r,
    );
    toast.success("Sent to your Edler Zain team");
  }, []);

  const thread = (section: string, compact = true) =>
    rec && (
      <CommentThread
        section={section}
        comments={rec.comments}
        postPath={`${base}/comments`}
        onAdded={added}
        compact={compact}
      />
    );

  const items: { value: Tab; label: string }[] = rec
    ? [
        ...(rec.kind === "deal"
          ? [{ value: "deal" as Tab, label: "Deal" }]
          : [
              { value: "plans" as Tab, label: "Tax plans" },
              { value: "returns" as Tab, label: "Tax returns" },
            ]),
        {
          value: "messages" as Tab,
          label: `Messages${rec.comments.length ? ` (${rec.comments.length})` : ""}`,
        },
      ]
    : [];

  return (
    <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
      <nav
        aria-label="Breadcrumb"
        className="mb-2 flex items-center gap-1 text-xs text-slate-500"
      >
        <Link href="/portal" className="hover:text-slate-900">
          Your records
        </Link>
        <ChevronRight className="h-3 w-3" aria-hidden />
        <span className="text-slate-700">{rec?.name ?? " "}</span>
      </nav>
      <h1 className="mb-6 text-2xl font-semibold tracking-tight">
        {rec?.name ?? " "}
      </h1>
      {error && <Alert tone="bad">{error}</Alert>}
      {!rec && !error && <Spinner />}
      {rec && tab && (
        <>
          <Tabs value={tab} onChange={setTab} items={items} />

          {tab === "plans" && (
            <div className="space-y-4">
              {rec.plans.length === 0 && (
                <EmptyState
                  title="No tax plans yet"
                  description="Your plan appears here when your team starts it."
                />
              )}
              {rec.plans.map((p) => {
                const latest = p.deliverables[0];
                return (
                  <Card
                    key={p.id}
                    title={`${p.tax_year} tax plan`}
                    actions={
                      latest ? (
                        <Badge tone="good">Ready to review</Badge>
                      ) : (
                        <Badge tone="neutral">In progress</Badge>
                      )
                    }
                  >
                    {latest ? (
                      <>
                        <div className="grid gap-3 sm:grid-cols-3">
                          {latest.summary.projected_total_tax && (
                            <Stat
                              label="Projected total tax"
                              value={usd(latest.summary.projected_total_tax)}
                              emphasis
                            />
                          )}
                          {latest.summary.projected_federal_tax && (
                            <Stat
                              label="Federal"
                              value={usd(latest.summary.projected_federal_tax)}
                            />
                          )}
                          {(latest.summary.individual_state_tax ||
                            latest.summary.entity_state_tax) && (
                            <Stat
                              label="State"
                              value={usd(
                                (
                                  Number(
                                    latest.summary.individual_state_tax ?? 0,
                                  ) +
                                  Number(latest.summary.entity_state_tax ?? 0)
                                ).toFixed(2),
                              )}
                            />
                          )}
                        </div>
                        <ul className="mt-4 divide-y divide-slate-100 rounded-md border border-slate-200">
                          {p.deliverables.map((d) => (
                            <li
                              key={d.id}
                              className="flex items-center gap-3 px-4 py-2 text-sm"
                            >
                              <FileText
                                className="h-4 w-4 text-slate-400"
                                aria-hidden
                              />
                              <span className="flex-1">
                                Tax plan, version {d.version}
                                <span className="ml-2 text-xs text-slate-500">
                                  shared {dateOnly(d.shared_at)}
                                </span>
                              </span>
                              <Button
                                size="sm"
                                variant="secondary"
                                icon={<Download className="h-4 w-4" />}
                                onClick={() =>
                                  download(
                                    `${base}/deliverables/${d.id}/pdf`,
                                    "Tax Plan.pdf",
                                  ).catch((e: unknown) =>
                                    toast.error(friendly(e)),
                                  )
                                }
                              >
                                Download
                              </Button>
                            </li>
                          ))}
                        </ul>
                        <p className="mt-3 text-xs text-slate-500">
                          Projections, not a guarantee of your final tax. They
                          rely on the facts and figures you gave us.
                        </p>
                      </>
                    ) : (
                      <p className="text-sm text-slate-500">
                        Your team is working on this plan. You can send
                        questions or new information below.
                      </p>
                    )}
                    {thread(`plan:${p.id}`, false)}
                  </Card>
                );
              })}
            </div>
          )}

          {tab === "returns" && (
            <div className="space-y-4">
              {rec.returns.length === 0 && (
                <EmptyState title="No tax returns in progress" />
              )}
              {rec.returns.map((r) => (
                <Card
                  key={r.id}
                  title={r.label}
                  actions={
                    <Badge tone={r.status === "filed" ? "good" : "info"}>
                      {RETURN_STATUS[r.status] ?? r.status}
                    </Badge>
                  }
                >
                  {r.documents.length > 0 && (
                    <>
                      <p className="mb-2 text-sm font-medium">
                        Documents we need
                      </p>
                      <ul className="divide-y divide-slate-100 rounded-md border border-slate-200">
                        {r.documents.map((d) => (
                          <li key={d.id} className="px-4 py-2 text-sm">
                            <div className="flex items-center gap-2">
                              <span className="flex-1">
                                {d.name}
                                {d.payer && (
                                  <span className="text-slate-500">
                                    {" "}
                                    ({d.payer})
                                  </span>
                                )}
                              </span>
                              <Badge
                                tone={
                                  d.status === "requested" ? "warn" : "good"
                                }
                              >
                                {DOC_STATUS[d.status] ?? d.status}
                              </Badge>
                            </div>
                            {thread(`doc:${d.id}`)}
                          </li>
                        ))}
                      </ul>
                    </>
                  )}
                  {thread(`return:${r.id}`)}
                </Card>
              ))}
            </div>
          )}

          {tab === "deal" && rec.deal && (
            <div className="space-y-4">
              <Card
                title="Deal overview"
                actions={
                  <Badge tone="brand">
                    {DEAL_STAGE_LABELS[rec.deal.stage] ?? rec.deal.stage}
                  </Badge>
                }
              >
                {rec.deal.description && (
                  <p className="text-sm text-slate-700">
                    {rec.deal.description}
                  </p>
                )}
                {Object.keys(rec.deal.dates).length > 0 && (
                  <dl className="mt-3 grid grid-cols-2 gap-2 text-sm sm:grid-cols-3">
                    {Object.entries(rec.deal.dates).map(([k, v]) => (
                      <div key={k}>
                        <dt className="text-xs capitalize text-slate-500">
                          {k.replace(/_/g, " ")}
                        </dt>
                        <dd>{dateOnly(v)}</dd>
                      </div>
                    ))}
                  </dl>
                )}
                {thread("deal", false)}
              </Card>
              <Card
                title="Document requests"
                description="What your team needs from you. Comment on any line."
              >
                {rec.deal.requests.length === 0 ? (
                  <p className="text-sm text-slate-500">No open requests.</p>
                ) : (
                  <ul className="divide-y divide-slate-100">
                    {rec.deal.requests.map((q) => (
                      <li key={q.id} className="py-3 text-sm">
                        <div className="flex items-start gap-2">
                          <span className="flex-1">
                            <span className="block text-xs text-slate-500">
                              {q.category}
                            </span>
                            {q.request}
                          </span>
                          {q.due_date && (
                            <span className="text-xs text-slate-500">
                              Due {dateOnly(q.due_date)}
                            </span>
                          )}
                          <Badge
                            tone={q.status === "received" ? "good" : "warn"}
                          >
                            {q.status === "received" ? "Received" : "Open"}
                          </Badge>
                        </div>
                        {thread(`request:${q.id}`)}
                      </li>
                    ))}
                  </ul>
                )}
              </Card>
            </div>
          )}

          {tab === "messages" && (
            <div className="space-y-4">
              <Card
                title="Message your team"
                description="Questions and new information for anything not covered above."
              >
                {thread("general", false)}
              </Card>
              {rec.comments.some((c) => c.section !== "general") && (
                <Card title="All comments">
                  <ul className="space-y-3">
                    {rec.comments
                      .filter((c) => c.section !== "general")
                      .map((c) => (
                        <li key={c.id} className="text-sm">
                          <p className="text-xs text-slate-500">
                            {c.section_label} · {c.author}
                          </p>
                          <p className="whitespace-pre-wrap">{c.body}</p>
                        </li>
                      ))}
                  </ul>
                </Card>
              )}
            </div>
          )}
        </>
      )}
    </main>
  );
}
