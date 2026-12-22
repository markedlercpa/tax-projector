"use client";

import {
  AlertCircle,
  CalendarRange,
  Check,
  GitCompare,
  Layers,
  Loader2,
  Lock,
  Network,
  SlidersHorizontal,
  Truck,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cx } from "@/components/ui";
import { STEP_HELP, stepHref } from "@/lib/steps";
import { usePlan } from "./PlanContext";

export default function StepRail() {
  const { status, tenantId, planId } = usePlan();
  const path = usePathname();
  return (
    <nav aria-label="Plan steps">
      <ol className="space-y-1">
        {status.steps.map((s, i) => {
          const href = stepHref(tenantId, planId, s.key);
          const active = path === href;
          const locked = s.state === "locked";
          const marker = (
            <span
              className={cx(
                "flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-xs font-semibold ring-1 ring-inset",
                s.state === "complete" &&
                  "bg-emerald-50 text-emerald-700 ring-emerald-200",
                s.state === "attention" &&
                  "bg-amber-50 text-amber-700 ring-amber-200",
                s.state === "in_progress" &&
                  "bg-brand-50 text-brand-700 ring-brand-200",
                s.state === "not_started" &&
                  "bg-white text-slate-600 ring-slate-300",
                locked && "bg-slate-50 text-slate-400 ring-slate-200",
              )}
            >
              {s.state === "complete" ? (
                <Check className="h-4 w-4" aria-hidden />
              ) : s.state === "attention" ? (
                <AlertCircle className="h-4 w-4" aria-hidden />
              ) : s.state === "in_progress" &&
                (s.key === "books" || s.key === "deliverable") &&
                s.summary.includes("ing") ? (
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
              ) : locked ? (
                <Lock className="h-3.5 w-3.5" aria-hidden />
              ) : (
                i + 1
              )}
            </span>
          );
          const body = (
            <div className="min-w-0">
              <p
                className={cx(
                  "text-sm font-medium",
                  locked ? "text-slate-400" : "text-slate-900",
                )}
              >
                {s.label}
              </p>
              <p className="truncate text-xs text-slate-500">
                {locked
                  ? "Locked until the step above is done"
                  : s.summary || STEP_HELP[s.key]}
              </p>
            </div>
          );
          return (
            <li key={s.key}>
              {locked ? (
                <div
                  className="flex items-center gap-3 rounded-lg px-3 py-2.5"
                  aria-disabled
                >
                  {marker}
                  {body}
                </div>
              ) : (
                <Link
                  href={href}
                  aria-current={active ? "step" : undefined}
                  className={cx(
                    "flex items-center gap-3 rounded-lg px-3 py-2.5 transition-colors",
                    active
                      ? "bg-white shadow-card ring-1 ring-slate-200"
                      : "hover:bg-white/70",
                  )}
                >
                  {marker}
                  {body}
                </Link>
              )}
            </li>
          );
        })}
      </ol>
      <p className="mt-5 px-3 text-xs font-semibold uppercase tracking-wide text-slate-400">
        Planning tools
      </p>
      <ul className="mt-1 space-y-0.5">
        {[
          {
            href: `/t/${tenantId}/plans/${planId}/inputs`,
            label: "Planning inputs",
            Icon: SlidersHorizontal,
          },
          {
            href: `/t/${tenantId}/plans/${planId}/scenarios`,
            label: "Scenarios",
            Icon: GitCompare,
          },
          {
            href: `/t/${tenantId}/plans/${planId}/multiyear`,
            label: "Multi-year and exit",
            Icon: CalendarRange,
          },
          {
            href: `/t/${tenantId}/plans/${planId}/assets`,
            label: "Fixed assets",
            Icon: Truck,
          },
          {
            href: `/t/${tenantId}/plans/${planId}/basis`,
            label: "Basis tracking",
            Icon: Layers,
          },
          {
            href: `/t/${tenantId}/structure`,
            label: "Entity structure",
            Icon: Network,
          },
        ].map(({ href, label, Icon }) => (
          <li key={href}>
            <Link
              href={href}
              aria-current={path === href ? "page" : undefined}
              className={cx(
                "flex items-center gap-2 rounded-lg px-3 py-2 text-sm",
                path === href
                  ? "bg-white font-medium shadow-card ring-1 ring-slate-200"
                  : "text-slate-600 hover:bg-white/70",
              )}
            >
              <Icon className="h-4 w-4 text-slate-400" aria-hidden />
              {label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
