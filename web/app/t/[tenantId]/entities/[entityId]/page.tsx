"use client";

import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Alert, Spinner } from "@/components/ui";
import { get } from "@/lib/api";
import { friendly } from "@/lib/format";
import type { Plan } from "@/lib/types";

/**
 * QuickBooks sends the user back here after connecting. Forward to the newest plan's Setup
 * step, which shows the result; with no plan, go to the client page.
 */
function Forward() {
  const { tenantId } = useParams<{ tenantId: string }>();
  const qbo = useSearchParams().get("qbo") ?? "";
  const router = useRouter();
  const [error, setError] = useState("");
  useEffect(() => {
    get<Plan[]>(`/t/${tenantId}/plans`)
      .then((plans) => {
        const q = qbo ? `?qbo=${encodeURIComponent(qbo)}` : "";
        router.replace(
          plans[0]
            ? `/t/${tenantId}/plans/${plans[0].id}/setup${q}`
            : `/t/${tenantId}`,
        );
      })
      .catch((e: unknown) => setError(friendly(e)));
  }, [tenantId, qbo, router]);
  return (
    <div className="mx-auto max-w-6xl px-6 py-8">
      {error ? (
        <Alert tone="bad">{error}</Alert>
      ) : (
        <Spinner label="Returning to setup" />
      )}
    </div>
  );
}

export default function EntityReturn() {
  return (
    <Suspense>
      <Forward />
    </Suspense>
  );
}
