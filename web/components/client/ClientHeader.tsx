"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { Badge, cx } from "@/components/ui";
import { get } from "@/lib/api";
import type { RecordKind, Workspace } from "@/lib/types";

const kindCache = new Map<string, RecordKind>();

const MODULE: Record<
  RecordKind,
  { href: string; label: string; badge: string }
> = {
  family: { href: "/families", label: "Families", badge: "Family" },
  company: { href: "/companies", label: "Companies", badge: "Company" },
  deal: { href: "/deals", label: "Deals", badge: "Deal" },
};

export function useRecordKind(tenantId: string): RecordKind | null {
  const [kind, setKind] = useState<RecordKind | null>(
    kindCache.get(tenantId) ?? null,
  );
  useEffect(() => {
    if (kindCache.has(tenantId)) return;
    get<Workspace>(`/t/${tenantId}`)
      .then((w) => {
        kindCache.set(tenantId, w.kind);
        setKind(w.kind);
      })
      .catch(() => undefined);
  }, [tenantId]);
  return kind;
}

export default function ClientHeader({
  tenantId,
  name,
}: {
  tenantId: string;
  name?: string;
}) {
  const path = usePathname();
  const kind = useRecordKind(tenantId);
  const base = `/t/${tenantId}`;
  const on = (p: string) => path.startsWith(p);
  const tabs =
    kind === "deal"
      ? [
          {
            href: `${base}/deal`,
            label: "Overview",
            active: path === `${base}/deal`,
          },
          {
            href: `${base}/deal/qofe`,
            label: "QofE and terms",
            active: on(`${base}/deal/qofe`),
          },
          {
            href: `${base}/deal/structure`,
            label: "Structure",
            active: on(`${base}/deal/structure`),
          },
          {
            href: `${base}/deal/tax`,
            label: "Tax model",
            active: on(`${base}/deal/tax`),
          },
          {
            href: `${base}/deal/diligence`,
            label: "Diligence",
            active: on(`${base}/deal/diligence`),
          },
          {
            href: `${base}/deal/valuation`,
            label: "Valuation",
            active: on(`${base}/deal/valuation`),
          },
          {
            href: `${base}/finance`,
            label: "Target books",
            active: on(`${base}/finance`),
          },
          {
            href: `${base}/team`,
            label: "Deal team",
            active: on(`${base}/team`),
          },
          {
            href: `${base}/client`,
            label: "Client portal",
            active: on(`${base}/client`),
          },
        ]
      : kind === "company"
        ? [
            {
              href: `${base}/finance`,
              label: "Accounting and finance",
              active: on(`${base}/finance`),
            },
            {
              href: base,
              label: "Business tax plans",
              active: path === base || on(`${base}/plans`),
            },
            {
              href: `${base}/returns`,
              label: "Tax returns",
              active: on(`${base}/returns`),
            },
            {
              href: `${base}/owners`,
              label: "Owners",
              active: on(`${base}/owners`),
            },
            { href: `${base}/team`, label: "Team", active: on(`${base}/team`) },
            {
              href: `${base}/client`,
              label: "Client portal",
              active: on(`${base}/client`),
            },
          ]
        : [
            {
              href: base,
              label: "Plans",
              active: path === base || on(`${base}/plans`),
            },
            {
              href: `${base}/structure`,
              label: "Structure",
              active: on(`${base}/structure`),
            },
            {
              href: `${base}/returns`,
              label: "Tax returns",
              active: on(`${base}/returns`),
            },
            {
              href: `${base}/companies`,
              label: "Companies",
              active: on(`${base}/companies`),
            },
            { href: `${base}/team`, label: "Team", active: on(`${base}/team`) },
            {
              href: `${base}/client`,
              label: "Client portal",
              active: on(`${base}/client`),
            },
          ];
  const mod = MODULE[kind ?? "family"];
  return (
    <div className="border-b border-slate-200 bg-white">
      <div className="mx-auto max-w-6xl px-4 pt-6 sm:px-6">
        <nav
          aria-label="Breadcrumb"
          className="mb-2 flex items-center gap-1 text-xs text-slate-500"
        >
          <Link href={mod.href} className="hover:text-slate-900">
            {mod.label}
          </Link>
          <ChevronRight className="h-3 w-3" aria-hidden />
          <span className="text-slate-700">{name ?? " "}</span>
        </nav>
        <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight">
          {name ?? " "}
          {kind && <Badge tone="brand">{mod.badge}</Badge>}
        </h1>
        <div className="mt-4 flex gap-1 overflow-x-auto" role="tablist">
          {kind &&
            tabs.map((t) => (
              <Link
                key={t.href}
                href={t.href}
                role="tab"
                aria-selected={t.active}
                className={cx(
                  "-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium",
                  t.active
                    ? "border-brand-600 text-brand-700"
                    : "border-transparent text-slate-500 hover:text-slate-800",
                )}
              >
                {t.label}
              </Link>
            ))}
          {!kind && <span className="h-9" />}
        </div>
      </div>
    </div>
  );
}
