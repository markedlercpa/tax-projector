"use client";

import {
  BarChart3,
  BookOpen,
  ClipboardCheck,
  FileText,
  Gauge,
  Landmark,
  Wallet,
} from "lucide-react";
import Link from "next/link";
import { useParams, usePathname } from "next/navigation";
import ClientHeader from "@/components/client/ClientHeader";
import {
  FinanceProvider,
  useFinance,
} from "@/components/finance/FinanceContext";
import { Alert, EmptyState, Select, Spinner, cx } from "@/components/ui";

const TABS = [
  { href: "", label: "Books", icon: BookOpen },
  { href: "/close", label: "Month-end close", icon: ClipboardCheck },
  { href: "/cash", label: "13-week cash", icon: Wallet },
  { href: "/scorecard", label: "Scorecard", icon: Gauge },
  { href: "/reports", label: "Reports", icon: FileText },
  { href: "/qofe", label: "QofE and value", icon: Landmark },
];

function Frame({ children }: { children: React.ReactNode }) {
  const { tenantId, ws, entities, entityId, setEntityId, overview, error } =
    useFinance();
  const path = usePathname();
  const root = `/t/${tenantId}/finance`;
  return (
    <div>
      <ClientHeader tenantId={tenantId} name={ws?.name} />
      <div className="mx-auto max-w-[1440px] px-4 py-6 sm:px-6">
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <nav className="flex flex-wrap gap-1" aria-label="Finance sections">
            {TABS.map((t) => {
              const href = root + t.href;
              const active =
                t.href === "" ? path === root : path.startsWith(href);
              const Icon = t.icon;
              return (
                <Link
                  key={t.href}
                  href={href}
                  aria-current={active ? "page" : undefined}
                  className={cx(
                    "inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium",
                    active
                      ? "bg-brand-50 text-brand-700"
                      : "text-slate-600 hover:bg-slate-100",
                  )}
                >
                  <Icon className="h-4 w-4" aria-hidden />
                  {t.label}
                </Link>
              );
            })}
          </nav>
          {entities.length > 0 && (
            <label className="flex items-center gap-2 text-sm text-slate-600">
              <BarChart3 className="h-4 w-4" aria-hidden />
              Company
              <Select
                value={entityId}
                onChange={(e) => setEntityId(e.target.value)}
                className="w-64"
              >
                {entities.map((e) => (
                  <option key={e.id} value={e.id}>
                    {e.legal_name}
                  </option>
                ))}
              </Select>
            </label>
          )}
        </div>
        {error && (
          <div className="mb-4">
            <Alert tone="bad">{error}</Alert>
          </div>
        )}
        {ws && entities.length === 0 ? (
          <EmptyState
            title="No companies yet"
            description="Add a company on the Structure tab, then load its books here."
          />
        ) : !overview ? (
          <Spinner />
        ) : (
          children
        )}
      </div>
    </div>
  );
}

export default function FinanceLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const { tenantId } = useParams<{ tenantId: string }>();
  return (
    <FinanceProvider tenantId={tenantId}>
      <Frame>{children}</Frame>
    </FinanceProvider>
  );
}
