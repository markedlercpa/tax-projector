"use client";

import {
  Briefcase,
  Building2,
  CalendarCheck,
  ChevronRight,
  FileText,
  Users,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { Alert, Badge, Card, PageHeader, Spinner, Stat } from "@/components/ui";
import { get } from "@/lib/api";
import { dateOnly, friendly } from "@/lib/format";
import { DEAL_STAGES, DEAL_STAGE_LABELS, SIDE_LABEL } from "@/lib/records";
import type { HomeData } from "@/lib/types";

const PLAN_STATUS: Record<string, string> = {
  draft: "Draft",
  in_review: "In review",
  final: "Final",
  archived: "Archived",
};

export default function HomePage() {
  const [data, setData] = useState<HomeData | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    get<HomeData>("/home")
      .then(setData)
      .catch((e: unknown) => setError(friendly(e)));
  }, []);
  const activeDeals = useMemo(
    () =>
      (data?.deals ?? []).filter(
        (d) => (d.deal_status ?? "active") === "active",
      ),
    [data],
  );
  const openPlans = useMemo(
    () =>
      (data?.plans ?? []).filter(
        (p) => p.status !== "final" && p.status !== "archived",
      ),
    [data],
  );

  return (
    <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <PageHeader
        title="Home"
        description="Your families, companies and deals, and what needs attention."
      />
      {error && <Alert tone="bad">{error}</Alert>}
      {!data && !error && <Spinner />}
      {data && (
        <div className="space-y-6">
          <div className="grid gap-4 sm:grid-cols-3">
            <Link href="/families">
              <Stat
                label="Families"
                value={data.families.length}
                hint="Personal finance and tax planning"
              />
            </Link>
            <Link href="/companies">
              <Stat
                label="Companies"
                value={data.companies.length}
                hint="Accounting, finance and business tax"
              />
            </Link>
            <Link href="/deals">
              <Stat
                label="Active deals"
                value={activeDeals.length}
                hint="Buyside and sellside"
              />
            </Link>
          </div>

          <Card
            title="Deals by stage"
            description="Active deals you are on."
            padded={false}
          >
            {activeDeals.length === 0 ? (
              <p className="px-5 py-4 text-sm text-slate-500">
                No active deals.
              </p>
            ) : (
              <div className="grid gap-4 p-5 md:grid-cols-2">
                {(["sell", "buy"] as const).map((side) => {
                  const rows = activeDeals.filter((d) => d.side === side);
                  if (rows.length === 0) return null;
                  return (
                    <div key={side}>
                      <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
                        {SIDE_LABEL[side]}
                      </p>
                      <ul className="space-y-2">
                        {DEAL_STAGES[side].map((st) => {
                          const inStage = rows.filter((d) => d.stage === st);
                          if (inStage.length === 0) return null;
                          return (
                            <li key={st}>
                              <p className="text-xs text-slate-500">
                                {DEAL_STAGE_LABELS[st]}
                              </p>
                              {inStage.map((d) => (
                                <Link
                                  key={d.id}
                                  href={`/t/${d.id}/deal`}
                                  className="mt-1 flex items-center gap-2 rounded-md border border-slate-200 px-3 py-2 text-sm hover:bg-slate-50"
                                >
                                  <Briefcase
                                    className="h-4 w-4 text-slate-400"
                                    aria-hidden
                                  />
                                  <span className="flex-1 truncate font-medium">
                                    {d.name}
                                  </span>
                                  <ChevronRight
                                    className="h-4 w-4 text-slate-400"
                                    aria-hidden
                                  />
                                </Link>
                              ))}
                            </li>
                          );
                        })}
                      </ul>
                    </div>
                  );
                })}
              </div>
            )}
          </Card>

          <div className="grid gap-6 md:grid-cols-2">
            <Card title="Open month-end closes" padded={false}>
              {data.open_closes.length === 0 ? (
                <p className="px-5 py-4 text-sm text-slate-500">
                  No open closes.
                </p>
              ) : (
                <ul className="divide-y divide-slate-100">
                  {data.open_closes.map((c) => (
                    <li key={`${c.company_id}-${c.period_end}`}>
                      <Link
                        href={`/t/${c.company_id}/finance/close`}
                        className="flex items-center gap-3 px-5 py-3 text-sm hover:bg-slate-50"
                      >
                        <CalendarCheck
                          className="h-4 w-4 text-slate-400"
                          aria-hidden
                        />
                        <span className="flex-1 truncate">{c.company}</span>
                        <span className="text-slate-500">
                          {dateOnly(c.period_end)}
                        </span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
            <Card title="Plans in progress" padded={false}>
              {openPlans.length === 0 ? (
                <p className="px-5 py-4 text-sm text-slate-500">
                  No plans in progress.
                </p>
              ) : (
                <ul className="divide-y divide-slate-100">
                  {openPlans.map((p) => (
                    <li key={p.plan_id}>
                      <Link
                        href={`/t/${p.record_id}/plans/${p.plan_id}`}
                        className="flex items-center gap-3 px-5 py-3 text-sm hover:bg-slate-50"
                      >
                        <FileText
                          className="h-4 w-4 text-slate-400"
                          aria-hidden
                        />
                        <span className="flex-1 truncate">
                          {p.record}{" "}
                          <span className="text-slate-500">{p.tax_year}</span>
                        </span>
                        <Badge>{PLAN_STATUS[p.status] ?? p.status}</Badge>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>

          <div className="grid gap-6 md:grid-cols-2">
            <Card title="Families" padded={false}>
              <ul className="divide-y divide-slate-100">
                {data.families.slice(0, 8).map((f) => (
                  <li key={f.id}>
                    <Link
                      href={`/t/${f.id}`}
                      className="flex items-center gap-3 px-5 py-3 text-sm hover:bg-slate-50"
                    >
                      <Users className="h-4 w-4 text-slate-400" aria-hidden />
                      <span className="flex-1 truncate">{f.name}</span>
                      <span className="text-xs text-slate-500">
                        {f.companies.length}{" "}
                        {f.companies.length === 1 ? "company" : "companies"}
                      </span>
                    </Link>
                  </li>
                ))}
                {data.families.length === 0 && (
                  <li className="px-5 py-4 text-sm text-slate-500">
                    No families yet.
                  </li>
                )}
              </ul>
            </Card>
            <Card title="Companies" padded={false}>
              <ul className="divide-y divide-slate-100">
                {data.companies.slice(0, 8).map((c) => (
                  <li key={c.id}>
                    <Link
                      href={`/t/${c.id}/finance`}
                      className="flex items-center gap-3 px-5 py-3 text-sm hover:bg-slate-50"
                    >
                      <Building2
                        className="h-4 w-4 text-slate-400"
                        aria-hidden
                      />
                      <span className="flex-1 truncate">{c.name}</span>
                      <span className="truncate text-xs text-slate-500">
                        {c.families.map((f) => f.name).join(", ")}
                      </span>
                    </Link>
                  </li>
                ))}
                {data.companies.length === 0 && (
                  <li className="px-5 py-4 text-sm text-slate-500">
                    No companies yet.
                  </li>
                )}
              </ul>
            </Card>
          </div>
        </div>
      )}
    </main>
  );
}
