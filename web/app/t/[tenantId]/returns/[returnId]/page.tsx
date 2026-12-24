"use client";

import { ArrowLeft, Download } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import ClientHeader from "@/components/client/ClientHeader";
import BusinessWorkpapers from "@/components/returns/Business";
import IndividualWorkpapers from "@/components/returns/Individual";
import { ReturnHeader } from "@/components/returns/shared";
import { Alert, Button, Spinner } from "@/components/ui";
import { download, get } from "@/lib/api";
import { friendly } from "@/lib/format";
import type { BusinessWorkpaper, IndividualWorkpaper } from "@/lib/returns";
import type { Workspace } from "@/lib/types";

export default function ReturnPage() {
  const { tenantId, returnId } = useParams<{
    tenantId: string;
    returnId: string;
  }>();
  const path = `/t/${tenantId}/returns/${returnId}`;
  const [ws, setWs] = useState<Workspace | null>(null);
  const [wp, setWp] = useState<BusinessWorkpaper | IndividualWorkpaper | null>(
    null,
  );
  const [error, setError] = useState("");

  const reload = useCallback(async () => {
    try {
      setWp(await get<BusinessWorkpaper | IndividualWorkpaper>(path));
      setError("");
    } catch (e) {
      setError(friendly(e));
    }
  }, [path]);

  useEffect(() => {
    get<Workspace>(`/t/${tenantId}`)
      .then(setWs)
      .catch(() => undefined);
    void reload();
  }, [tenantId, reload]);

  async function exportXlsx() {
    try {
      await download(`${path}/export`, "Tax Workpapers.xlsx");
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  return (
    <>
      <ClientHeader tenantId={tenantId} name={ws?.name} />
      <main className="mx-auto max-w-[1440px] space-y-4 px-4 py-6 sm:px-6">
        <div className="flex items-center justify-between">
          <Link
            href={`/t/${tenantId}/returns`}
            className="inline-flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900"
          >
            <ArrowLeft className="h-4 w-4" /> All returns
          </Link>
          {wp && (
            <Button
              variant="secondary"
              icon={<Download className="h-4 w-4" />}
              onClick={exportXlsx}
            >
              {wp.return.kind === "business"
                ? "Export workpapers (Excel)"
                : "Export input listing (Excel)"}
            </Button>
          )}
        </div>
        {error && <Alert tone="bad">{error}</Alert>}
        {!wp && !error && <Spinner />}
        {wp && (
          <>
            <ReturnHeader
              path={path}
              ret={wp.return}
              checks={wp.checks}
              notice={wp.draft_notice}
              ratesVerified={wp.rates_verified}
              onChange={reload}
            />
            {wp.return.kind === "business" ? (
              <BusinessWorkpapers
                path={path}
                wp={wp as BusinessWorkpaper}
                reload={reload}
              />
            ) : (
              <IndividualWorkpapers
                path={path}
                wp={wp as IndividualWorkpaper}
                reload={reload}
              />
            )}
          </>
        )}
      </main>
    </>
  );
}
