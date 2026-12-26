"use client";

import { useMsal } from "@azure/msal-react";
import { Briefcase, Building2, Home, LogOut, Users } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState } from "react";
import AtlasLogo from "@/components/AtlasLogo";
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
      <ul className="sticky top-16 space-y-1 p-3">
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
  const path = usePathname();
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    get<Me>("/me")
      .then(setMe)
      .catch((e: unknown) => setError(friendly(e)));
  }, []);
  // People with no firm role are clients: they get the client portal and nothing else.
  const client = me !== null && me.roles.length === 0;
  useEffect(() => {
    if (client && !path.startsWith("/portal")) router.replace("/portal");
  }, [client, path, router]);
  const name = me?.name || accounts[0]?.name || "";
  if (client)
    return (
      <div className="flex min-h-screen flex-col bg-slate-50">
        <header className="sticky top-0 z-30 border-b border-slate-200 bg-white">
          <div className="mx-auto flex h-16 max-w-4xl items-center justify-between px-4 sm:px-6">
            <Link href="/portal" aria-label="Your Edler Zain portal">
              <AtlasLogo />
            </Link>
            <div className="flex items-center gap-3">
              <span className="hidden text-sm font-medium sm:block">
                {name}
              </span>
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
        <div className="flex-1">
          {path.startsWith("/portal") ? children : null}
        </div>
        <footer className="border-t border-slate-200 bg-white py-4 text-center text-xs text-slate-500">
          Edler Zain, 11200 Rockville Pike, Suite 250, North Bethesda, MD 20852
          · 301-652-8590
        </footer>
      </div>
    );
  return (
    <MeContext.Provider value={me}>
      <div className="flex min-h-screen flex-col">
        <header className="sticky top-0 z-30 border-b border-slate-200 bg-white">
          <div className="flex h-16 items-center justify-between px-4 sm:px-6">
            <Link href="/" aria-label="Edler Zain Atlas home">
              <AtlasLogo />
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
            {error && (
              <div className="mx-auto max-w-6xl px-4 pt-4 sm:px-6">
                <Alert tone="bad">{error}</Alert>
              </div>
            )}
            {me || error ? children : null}
          </div>
        </div>
      </div>
    </MeContext.Provider>
  );
}
