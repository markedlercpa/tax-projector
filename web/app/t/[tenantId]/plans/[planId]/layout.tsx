"use client";

import { ChevronRight, ShieldAlert } from "lucide-react";
import { useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { PlanProvider, usePlan } from "@/components/plan/PlanContext";
import StepRail from "@/components/plan/StepRail";
import AssistantPanel from "@/components/plan/AssistantPanel";
import { Alert, Badge, Spinner } from "@/components/ui";
import { dateOnly } from "@/lib/format";

function PlanFrame({ children }: { children: React.ReactNode }) {
  const { ws, plan, status, base } = usePlan();
  // Bumped when the assistant applies a change, so the open page reloads its data.
  const [version, setVersion] = useState(0);
  return (
    <div>
      <div className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-4 sm:px-6">
          <div>
            <nav
              aria-label="Breadcrumb"
              className="mb-1 flex items-center gap-1 text-xs text-slate-500"
            >
              <Link href="/" className="hover:text-slate-900">
                Clients
              </Link>
              <ChevronRight className="h-3 w-3" aria-hidden />
              <Link href={base} className="hover:text-slate-900">
                {ws.name}
              </Link>
            </nav>
            <h1 className="text-lg font-semibold">
              {ws.name} <span className="font-normal text-slate-400">·</span>{" "}
              {plan.tax_year} plan
            </h1>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge>Books through {dateOnly(plan.ytd_period_end)}</Badge>
            <Badge>{plan.basis} basis</Badge>
            <Link href={`/rates/${plan.tax_year}`} title="Open the rate table">
              {status.rates_verified ? (
                <Badge tone="good">Rates verified</Badge>
              ) : (
                <Badge tone="warn">
                  <ShieldAlert className="h-3 w-3" aria-hidden /> Rates
                  unverified
                </Badge>
              )}
            </Link>
          </div>
        </div>
      </div>
      <div className="mx-auto grid max-w-[1440px] gap-6 px-4 py-6 sm:px-6 lg:grid-cols-[232px_minmax(0,1fr)]">
        <aside className="lg:sticky lg:top-20 lg:self-start">
          <StepRail />
        </aside>
        <main key={version} className="min-w-0">
          {children}
        </main>
      </div>
      <AssistantPanel onApplied={() => setVersion((v) => v + 1)} />
    </div>
  );
}

export default function PlanLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const { tenantId, planId } = useParams<{
    tenantId: string;
    planId: string;
  }>();
  return (
    <PlanProvider
      tenantId={tenantId}
      planId={planId}
      fallback={(error) => (
        <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
          {error ? <Alert tone="bad">{error}</Alert> : <Spinner />}
        </div>
      )}
    >
      <PlanFrame>{children}</PlanFrame>
    </PlanProvider>
  );
}
