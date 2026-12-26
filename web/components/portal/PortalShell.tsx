"use client";

import { LogOut } from "lucide-react";
import Link from "next/link";
import AppLogo from "@/components/AppLogo";
import { Button } from "@/components/ui";

/** The client portal frame: logo, the client's name, sign out, firm footer. No staff nav. */
export default function PortalShell({
  name,
  onSignOut,
  children,
}: {
  name: string;
  onSignOut?: () => void;
  children: React.ReactNode;
}) {
  return (
    <div className="flex min-h-screen flex-col bg-slate-50">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white">
        <div className="mx-auto flex h-16 max-w-4xl items-center justify-between px-4 sm:px-6">
          <Link href="/portal" aria-label="Your Gameplan portal">
            <AppLogo />
          </Link>
          {onSignOut && (
            <div className="flex items-center gap-3">
              <span className="hidden text-sm font-medium sm:block">
                {name}
              </span>
              <Button
                variant="ghost"
                size="sm"
                icon={<LogOut className="h-4 w-4" />}
                onClick={onSignOut}
              >
                Sign out
              </Button>
            </div>
          )}
        </div>
      </header>
      <div className="flex-1">{children}</div>
      <footer className="border-t border-slate-200 bg-white py-4 text-center text-xs text-slate-500">
        Edler Zain, 11200 Rockville Pike, Suite 250, North Bethesda, MD 20852 ·
        301-652-8590
      </footer>
    </div>
  );
}
