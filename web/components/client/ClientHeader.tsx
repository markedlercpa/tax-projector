"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cx } from "@/components/ui";

export default function ClientHeader({ tenantId, name }: { tenantId: string; name?: string }) {
  const path = usePathname();
  const base = `/t/${tenantId}`;
  const tabs = [
    { href: base, label: "Plans", active: path === base },
    { href: `${base}/structure`, label: "Structure", active: path.startsWith(`${base}/structure`) },
    { href: `${base}/finance`, label: "Accounting and finance", active: path.startsWith(`${base}/finance`) },
    { href: `${base}/team`, label: "Team", active: path.startsWith(`${base}/team`) },
  ];
  return (
    <div className="border-b border-slate-200 bg-white">
      <div className="mx-auto max-w-6xl px-4 pt-6 sm:px-6">
        <nav aria-label="Breadcrumb" className="mb-2 flex items-center gap-1 text-xs text-slate-500">
          <Link href="/" className="hover:text-slate-900">
            Clients
          </Link>
          <ChevronRight className="h-3 w-3" aria-hidden />
          <span className="text-slate-700">{name ?? " "}</span>
        </nav>
        <h1 className="text-2xl font-semibold tracking-tight">{name ?? " "}</h1>
        <div className="mt-4 flex gap-1" role="tablist">
          {tabs.map((t) => (
            <Link
              key={t.href}
              href={t.href}
              role="tab"
              aria-selected={t.active}
              className={cx(
                "-mb-px border-b-2 px-3 py-2 text-sm font-medium",
                t.active ? "border-brand-600 text-brand-700" : "border-transparent text-slate-500 hover:text-slate-800",
              )}
            >
              {t.label}
            </Link>
          ))}
        </div>
      </div>
    </div>
  );
}
