"use client";

import { useEffect } from "react";
import { Alert, Button } from "@/components/ui";

/** Keeps a crash on one plan page from blanking the app. Logs the error name only. */
export default function PlanError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error("Plan page error", error.name, error.digest ?? "");
  }, [error]);
  return (
    <div className="mx-auto max-w-xl p-6">
      <Alert tone="bad" title="This page hit an error">
        <p>
          Try again. If it keeps happening, run the calculation again or tell
          the team which page and plan.
        </p>
        <Button className="mt-3" size="sm" onClick={reset}>
          Try again
        </Button>
      </Alert>
    </div>
  );
}
