"use client";

import { Check } from "lucide-react";
import { cx } from "@/components/ui";
import type { Step } from "@/lib/types";

/** Compact horizontal progress for a plan card. */
export default function StepProgress({ steps }: { steps: Step[] }) {
  return (
    <ol className="flex items-center gap-1" aria-label="Plan progress">
      {steps.map((s) => (
        <li
          key={s.key}
          className="flex flex-1 flex-col gap-1"
          title={`${s.label}: ${s.summary || s.state}`}
        >
          <span
            className={cx(
              "h-1.5 rounded-full",
              s.state === "complete" && "bg-emerald-500",
              s.state === "attention" && "bg-amber-400",
              s.state === "in_progress" && "bg-brand-400",
              (s.state === "not_started" || s.state === "locked") &&
                "bg-slate-200",
            )}
          />
          <span className="flex items-center gap-1 truncate text-[11px] text-slate-500">
            {s.state === "complete" && (
              <Check className="h-3 w-3 text-emerald-600" aria-hidden />
            )}
            {s.label}
          </span>
        </li>
      ))}
    </ol>
  );
}
