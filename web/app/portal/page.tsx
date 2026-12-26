"use client";

import { Briefcase, Building2, ChevronRight, Users } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Alert, Card, EmptyState, PageHeader, Spinner } from "@/components/ui";
import { get } from "@/lib/api";
import { friendly } from "@/lib/format";
import type { PortalMe } from "@/lib/portal";

const ICON = { family: Users, company: Building2, deal: Briefcase };
const KIND = { family: "Family", company: "Company", deal: "Deal" };

export default function PortalHome() {
  const router = useRouter();
  const [me, setMe] = useState<PortalMe | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    get<PortalMe>("/portal/me")
      .then((m) => {
        const only = m.records.length === 1 ? m.records[0] : undefined;
        if (only && !m.is_firm) router.replace(`/portal/${only.id}`);
        else setMe(m);
      })
      .catch((e: unknown) => setError(friendly(e)));
  }, [router]);
  return (
    <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
      <PageHeader
        title={me?.name ? `Welcome, ${me.name.split(" ")[0]}` : "Welcome"}
        description="Your tax plans, returns and deals with Edler Zain."
      />
      {error && <Alert tone="bad">{error}</Alert>}
      {!me && !error && <Spinner />}
      {me && me.records.length === 0 && (
        <EmptyState
          title="Nothing shared with you yet"
          description="Your Edler Zain team will add you to your family, companies or deals."
        />
      )}
      {me && me.records.length > 0 && (
        <Card padded={false}>
          <ul className="divide-y divide-slate-100">
            {me.records.map((r) => {
              const Icon = ICON[r.kind];
              return (
                <li key={r.id}>
                  <Link
                    href={`/portal/${r.id}`}
                    className="flex items-center gap-3 px-5 py-4 hover:bg-slate-50"
                  >
                    <Icon className="h-5 w-5 text-brand-600" aria-hidden />
                    <span className="flex-1">
                      <span className="block font-medium">{r.name}</span>
                      <span className="text-xs text-slate-500">
                        {KIND[r.kind]}
                      </span>
                    </span>
                    <ChevronRight
                      className="h-4 w-4 text-slate-400"
                      aria-hidden
                    />
                  </Link>
                </li>
              );
            })}
          </ul>
        </Card>
      )}
    </main>
  );
}
