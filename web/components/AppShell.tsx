"use client";

import { useMsal } from "@azure/msal-react";
import {
  Briefcase,
  Building2,
  Calculator,
  Home,
  LogOut,
  Users,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, useContext, useEffect, useState } from "react";
import { Alert, Button, cx } from "@/components/ui";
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

const NAV = [
  { href: "/", label: "Home", icon: Home },
  { href: "/families", label: "Families", icon: Users },
  { href: "/companies", label: "Companies", icon: Building2 },
  { href: "/deals", label: "Deals", icon: Briefcase },
];

function Sidebar() {
  const path = usePathname();
  return (
    <nav
      aria-label="Modules"
      className="hidden w-52 shrink-0 border-r border-slate-200 bg-white md:block"
    >
      <ul className="sticky top-14 space-y-1 p-3">
        {NAV.map((n) => {
          const active =
            n.href === "/" ? path === "/" : path.startsWith(n.href);
          const Icon = n.icon;
          return (
            <li key={n.href}>
              <Link
                href={n.href}
                aria-current={active ? "page" : undefined}
                className={cx(
                  "flex items-center gap-2 rounded-md px-3 py-2 text-sm font-medium",
                  active
                    ? "bg-brand-50 text-brand-700"
                    : "text-slate-600 hover:bg-slate-50 hover:text-slate-900",
                )}
              >
                <Icon className="h-4 w-4" aria-hidden />
                {n.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

function MobileNav() {
  const path = usePathname();
  return (
    <nav
      aria-label="Modules"
      className="flex gap-1 overflow-x-auto border-b border-slate-200 bg-white px-4 py-2 md:hidden"
    >
      {NAV.map((n) => {
        const active = n.href === "/" ? path === "/" : path.startsWith(n.href);
        return (
          <Link
            key={n.href}
            href={n.href}
            className={cx(
              "rounded-md px-3 py-1.5 text-sm font-medium",
              active ? "bg-brand-50 text-brand-700" : "text-slate-600",
            )}
          >
            {n.label}
          </Link>
        );
      })}
    </nav>
  );
}

export default function AppShell({ children }: { children: React.ReactNode }) {
  const { instance, accounts } = useMsal();
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    get<Me>("/me")
      .then(setMe)
      .catch((e: unknown) => setError(friendly(e)));
  }, []);
  const name = me?.name || accounts[0]?.name || "";
  return (
    <MeContext.Provider value={me}>
      <div className="flex min-h-screen flex-col">
        <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur">
          <div className="flex h-14 items-center justify-between px-4 sm:px-6">
            <Link
              href="/"
              className="flex items-center gap-2 font-semibold text-slate-900"
            >
              <span className="flex h-7 w-7 items-center justify-center rounded-md bg-brand-600 text-white">
                <Calculator className="h-4 w-4" aria-hidden />
              </span>
              <span>Tax Planning</span>
              <span className="hidden text-sm font-normal text-slate-400 sm:inline">
                Edler Zain
              </span>
            </Link>
            <div className="flex items-center gap-3">
              <div className="hidden text-right sm:block">
                <p className="text-sm font-medium leading-tight">{name}</p>
                <p className="text-xs leading-tight text-slate-500">
                  {me?.roles.join(", ") || " "}
                </p>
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
              <Button
                variant="ghost"
                size="sm"
                icon={<LogOut className="h-4 w-4" />}
                onClick={() => instance.logoutRedirect()}
              >
                Sign out
              </Button>
            </div>
          </div>
        </header>
        <MobileNav />
        <div className="flex flex-1">
          <Sidebar />
          <div className="min-w-0 flex-1">
            {(error || (me && me.roles.length === 0)) && (
              <div className="mx-auto max-w-6xl px-4 pt-4 sm:px-6">
                {error && <Alert tone="bad">{error}</Alert>}
                {me && me.roles.length === 0 && (
                  <Alert tone="warn" title="No Tax Planning role">
                    Ask an Admin to assign you a role in Entra ID, then sign in
                    again.
                  </Alert>
                )}
              </div>
            )}
            {children}
          </div>
        </div>
      </div>
    </MeContext.Provider>
  );
}
