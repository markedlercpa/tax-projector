"use client";

import { Building2, ChevronRight, Search } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import {
  Alert,
  Card,
  EmptyState,
  Input,
  PageHeader,
  Spinner,
} from "@/components/ui";
import { get } from "@/lib/api";
import { friendly, pct } from "@/lib/format";
import type { HomeData } from "@/lib/types";

export default function Companies() {
  const [data, setData] = useState<HomeData | null>(null);
  const [q, setQ] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    get<HomeData>("/home")
      .then(setData)
      .catch((e: unknown) => setError(friendly(e)));
  }, []);
  const shown = useMemo(
    () =>
      (data?.companies ?? []).filter((c) =>
        c.name.toLowerCase().includes(q.trim().toLowerCase()),
      ),
    [data, q],
  );
  return (
    <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <PageHeader
        title="Companies"
        description="Accounting, finance and business tax. Add a company from the family that owns it; a company owned by more than one family is linked to each."
      />
      {error && <Alert tone="bad">{error}</Alert>}
      {!data && !error && <Spinner />}
      {data && data.companies.length === 0 && (
        <EmptyState
          icon={<Building2 className="h-8 w-8" />}
          title="No companies yet"
          description="Open a family and add its companies on the Companies tab or the Structure chart."
        />
      )}
      {data && data.companies.length > 0 && (
        <Card padded={false}>
          <div className="border-b border-slate-100 p-3">
            <div className="relative w-full max-w-sm">
              <Search
                className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400"
                aria-hidden
              />
              <Input
                aria-label="Search companies"
                placeholder="Search companies"
                className="pl-9"
                value={q}
                onChange={(e) => setQ(e.target.value)}
              />
            </div>
          </div>
          <ul className="divide-y divide-slate-100">
            {shown.map((c) => (
              <li key={c.id}>
                <Link
                  href={`/t/${c.id}/finance`}
                  className="flex items-center gap-4 px-5 py-4 hover:bg-slate-50"
                >
                  <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-500">
                    <Building2 className="h-4 w-4" aria-hidden />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-medium text-slate-900">
                      {c.name}
                    </p>
                    <p className="truncate text-xs text-slate-500">
                      {c.families.length === 0
                        ? "No owning family on file"
                        : c.families
                            .map(
                              (f) =>
                                `${f.name}${f.pct ? ` (${pct(f.pct)})` : ""}`,
                            )
                            .join(", ")}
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
                No companies match “{q}”.
              </li>
            )}
          </ul>
        </Card>
      )}
    </main>
  );
}
