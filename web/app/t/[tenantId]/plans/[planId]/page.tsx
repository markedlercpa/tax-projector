"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { usePlan } from "@/components/plan/PlanContext";
import { Spinner } from "@/components/ui";
import { stepHref } from "@/lib/steps";

/** Opening a plan lands on the step that needs work. */
export default function PlanIndex() {
  const { status, tenantId, planId } = usePlan();
  const router = useRouter();
  useEffect(() => {
    router.replace(stepHref(tenantId, planId, status.current_step));
  }, [router, status.current_step, tenantId, planId]);
  return <Spinner />;
}
