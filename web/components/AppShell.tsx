"use client";

import { useMsal } from "@azure/msal-react";
import { Calculator, LogOut } from "lucide-react";
import Link from "next/link";
import { createContext, useContext, useEffect, useState } from "react";
import { Alert, Button } from "@/components/ui";
import { get } from "@/lib/api";
import { friendly } from "@/lib/format";
import type { Me } from "@/lib/types";

const MeContext = createContext<Me | null>(null);
export const useMe = () => useContext(MeContext);

function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase())
    .join("");
}

export default function AppShell({ children }: { children: React.ReactNode }) {
  const { instance, accounts } = useMsal();
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    get<Me>("/me").then(setMe).catch((e: unknown) => setError(friendly(e)));
  }, []);
  const name = me?.name || accounts[0]?.name || "";
  return (
    <MeContext.Provider value={me}>
      <div className="flex min-h-screen flex-col">
        <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur">
          <div className="flex h-14 items-center justify-between px-4 sm:px-6">
            <Link href="/" className="flex items-center gap-2 font-semibold text-slate-900">
              <span className="flex h-7 w-7 items-center justify-center rounded-md bg-brand-600 text-white">
                <Calculator className="h-4 w-4" aria-hidden />
              </span>
              <span>Tax Planning</span>
              <span className="hidden text-sm font-normal text-slate-400 sm:inline">Edler Zain</span>
            </Link>
            <div className="flex items-center gap-3">
              <div className="hidden text-right sm:block">
                <p className="text-sm font-medium leading-tight">{name}</p>
                <p className="text-xs leading-tight text-slate-500">{me?.roles.join(", ") || " "}</p>
              </div>
              <span
                className="flex h-8 w-8 items-center justify-center rounded-full bg-brand-100 text-xs font-semibold text-brand-700"
                aria-hidden
              >
                {initials(name)}
              </span>
              <a
                href="mailto:mark@edlerzain.com?subject=Tax%20Planning%20support"
                className="text-sm font-medium text-slate-600 hover:text-slate-900"
              >
                Support
              </a>
              <Button variant="ghost" size="sm" icon={<LogOut className="h-4 w-4" />} onClick={() => instance.logoutRedirect()}>
                Sign out
              </Button>
            </div>
          </div>
        </header>
        <div className="flex-1">
          {(error || (me && me.roles.length === 0)) && (
            <div className="mx-auto max-w-6xl px-4 pt-4 sm:px-6">
              {error && <Alert tone="bad">{error}</Alert>}
              {me && me.roles.length === 0 && (
                <Alert tone="warn" title="No Tax Planning role">
                  Ask an Admin to assign you a role in Entra ID, then sign in again.
                </Alert>
              )}
            </div>
          )}
          {children}
        </div>
      </div>
    </MeContext.Provider>
  );
}
