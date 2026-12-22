"use client";

import { ArrowRight, Lock } from "lucide-react";
import { Alert, ButtonLink, Card } from "@/components/ui";
import { STEP_HELP, STEP_ORDER, stepHref } from "@/lib/steps";
import type { StepKey } from "@/lib/types";
import { usePlan } from "./PlanContext";

/**
 * Frame for every step: title, one-line purpose, blockers, the step's content and a
 * "Continue" link once the step is complete. A locked step explains what to finish first.
 */
export default function StepPage({
  step: key,
  actions,
  children,
}: {
  step: StepKey;
  actions?: React.ReactNode;
  children: React.ReactNode;
}) {
  const { status, step, tenantId, planId } = usePlan();
  const s = step(key);
  const idx = STEP_ORDER.indexOf(key);
  const next = STEP_ORDER[idx + 1];

  if (s.state === "locked") {
    const blocking = status.steps.find((x) => x.state !== "complete")!;
    return (
      <>
        <Header title={s.label} help={STEP_HELP[key]} />
        <Card>
          <div className="flex flex-col items-center py-8 text-center">
            <Lock className="h-8 w-8 text-slate-300" aria-hidden />
            <p className="mt-3 font-medium">Finish {blocking.label} first</p>
            <ul className="mt-2 space-y-1 text-sm text-slate-500">
              {blocking.blockers.map((b) => (
                <li key={b}>{b}</li>
              ))}
            </ul>
            <ButtonLink
              className="mt-5"
              href={stepHref(tenantId, planId, blocking.key)}
              icon={<ArrowRight className="h-4 w-4" />}
            >
              Go to {blocking.label}
            </ButtonLink>
          </div>
        </Card>
      </>
    );
  }

  const nextStep = next ? step(next) : null;
  return (
    <>
      <Header title={s.label} help={STEP_HELP[key]} actions={actions} />
      {s.state === "attention" && s.blockers.length > 0 && (
        <div className="mb-5">
          <Alert
            tone="warn"
            title={
              s.blockers.length === 1
                ? "1 item needs attention"
                : `${s.blockers.length} items need attention`
            }
          >
            <ul className="list-disc space-y-0.5 pl-4">
              {s.blockers.map((b) => (
                <li key={b}>{b}</li>
              ))}
            </ul>
          </Alert>
        </div>
      )}
      <div className="space-y-5">{children}</div>
      {s.state === "complete" && nextStep && (
        <div className="mt-6 flex items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50 px-5 py-4">
          <p className="text-sm text-emerald-900">
            <span className="font-medium">{s.label} is complete.</span> Next:{" "}
            {nextStep.label.toLowerCase()}.
          </p>
          <ButtonLink
            href={stepHref(tenantId, planId, nextStep.key)}
            icon={<ArrowRight className="h-4 w-4" />}
          >
            Continue to {nextStep.label}
          </ButtonLink>
        </div>
      )}
    </>
  );
}

function Header({
  title,
  help,
  actions,
}: {
  title: string;
  help: string;
  actions?: React.ReactNode;
}) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        <p className="mt-0.5 text-sm text-slate-500">{help}</p>
      </div>
      {actions && (
        <div className="flex flex-wrap items-center gap-2">{actions}</div>
      )}
    </div>
  );
}
