"use client";

import { ChevronRight, Users } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import ClientHeader from "@/components/client/ClientHeader";
import { Alert, Card, EmptyState, Spinner } from "@/components/ui";
import { get } from "@/lib/api";
import { friendly, pct } from "@/lib/format";
import type { Workspace } from "@/lib/types";

type Owner = { family_id: string; family_name: string; pct: string | null };

export default function CompanyOwners() {
  const { tenantId } = useParams<{ tenantId: string }>();
  const base = `/t/${tenantId}`;
  const [ws, setWs] = useState<Workspace | null>(null);
  const [rows, setRows] = useState<Owner[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    Promise.all([get<Workspace>(base), get<Owner[]>(`${base}/owners`)])
      .then(([w, o]) => {
        setWs(w);
        setRows(o);
      })
      .catch((e: unknown) => setError(friendly(e)));
  }, [base]);
  return (
    <>
      <ClientHeader tenantId={tenantId} name={ws?.name} />
      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        {error && <Alert tone="bad">{error}</Alert>}
        {!rows && !error && <Spinner />}
        {rows && (
          <Card
            title="Owning families"
            description="Each family's people's direct share, from its ownership chart. Change ownership on the family's Structure tab; each family's tax plan picks up its share of this company."
            padded={false}
          >
            {rows.length === 0 ? (
              <div className="p-5">
                <EmptyState
                  icon={<Users className="h-8 w-8" />}
                  title="No owning family on file"
                />
              </div>
            ) : (
              <ul className="divide-y divide-slate-100">
                {rows.map((o) => (
                  <li key={o.family_id}>
                    <Link
                      href={`/t/${o.family_id}/structure`}
                      className="flex items-center gap-4 px-5 py-4 hover:bg-slate-50"
                    >
                      <Users className="h-4 w-4 text-slate-400" aria-hidden />
                      <span className="flex-1 font-medium">
                        {o.family_name || "A family you are not on"}
                      </span>
                      <span className="text-sm tabular-nums text-slate-600">
                        {o.pct ? pct(o.pct) : "Not set"}
                      </span>
                      <ChevronRight
                        className="h-4 w-4 text-slate-400"
                        aria-hidden
                      />
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        )}
      </main>
    </>
  );
}
