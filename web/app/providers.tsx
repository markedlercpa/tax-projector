"use client";

import { EventType, type AuthenticationResult } from "@azure/msal-browser";
import { MsalProvider, useIsAuthenticated, useMsal } from "@azure/msal-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Toaster } from "sonner";
import AppShell from "@/components/AppShell";
import { Alert, Button, Spinner } from "@/components/ui";
import AppLogo from "@/components/AppLogo";
import AuthCard from "@/components/AuthCard";
import PortalShell from "@/components/portal/PortalShell";
import {
  clientSession,
  signOutClient,
  type ClientSession,
} from "@/lib/clientAuth";
import { apiScope, getMsal, msalConfigured } from "@/lib/msal";

function Splash({ children }: { children: React.ReactNode }) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-white px-4">
      <div className="w-full max-w-sm rounded-xl border border-slate-200 bg-white p-8 shadow-card">
        <div className="mb-6">
          <AppLogo size="lg" />
        </div>
        {children}
      </div>
    </main>
  );
}

function FirmSignIn() {
  const { instance, inProgress } = useMsal();
  return (
    <AuthCard
      footer={
        <>
          Are you a client?{" "}
          <Link
            href="/portal/login"
            className="font-medium text-brand-700 hover:underline"
          >
            Client sign in
          </Link>
        </>
      }
    >
      <h1 className="text-lg font-semibold">Edler Zain team sign in</h1>
      <p className="mt-1 text-sm text-slate-500">
        Sign in with your Edler Zain Microsoft account.
      </p>
      <Button
        className="mt-6 w-full"
        loading={inProgress !== "none"}
        onClick={() => instance.loginRedirect({ scopes: [apiScope] })}
      >
        Sign in with Microsoft
      </Button>
    </AuthCard>
  );
}

/** A client signed in on the client page: a Gameplan session cookie, no Microsoft account. */
function ClientCookieGate({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [session, setSession] = useState<ClientSession | null>(null);
  useEffect(() => {
    clientSession()
      .then(setSession)
      .catch(() => router.replace("/portal/login"));
  }, [router]);
  if (!session)
    return (
      <AuthCard>
        <Spinner />
      </AuthCard>
    );
  return (
    <PortalShell
      name={session.name || session.email}
      onSignOut={() =>
        void signOutClient().finally(() => router.replace("/portal/login"))
      }
    >
      {children}
    </PortalShell>
  );
}

const OPEN_PATHS = ["/portal/login", "/portal/auth"];

function Gate({ children }: { children: React.ReactNode }) {
  const authed = useIsAuthenticated();
  const path = usePathname();
  if (OPEN_PATHS.some((p) => path.startsWith(p))) return <>{children}</>;
  if (authed) return <AppShell>{children}</AppShell>;
  if (path.startsWith("/portal"))
    return <ClientCookieGate>{children}</ClientCookieGate>;
  return <FirmSignIn />;
}

export default function Providers({ children }: { children: React.ReactNode }) {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    if (!msalConfigured) return;
    const msal = getMsal();
    msal
      .initialize()
      .then(() => msal.handleRedirectPromise())
      .then((r) => {
        const acct = r?.account ?? msal.getAllAccounts()[0];
        if (acct) msal.setActiveAccount(acct);
        msal.addEventCallback((e) => {
          if (e.eventType === EventType.LOGIN_SUCCESS && e.payload) {
            msal.setActiveAccount((e.payload as AuthenticationResult).account);
          }
        });
        setReady(true);
      })
      .catch(() => setReady(true));
  }, []);
  if (!msalConfigured) {
    return (
      <Splash>
        <Alert tone="bad" title="Sign-in is not configured">
          Set NEXT_PUBLIC_ENTRA_TENANT_ID, NEXT_PUBLIC_ENTRA_CLIENT_ID and
          NEXT_PUBLIC_API_SCOPE on the web service, then redeploy.
        </Alert>
      </Splash>
    );
  }
  if (!ready)
    return (
      <Splash>
        <Spinner />
      </Splash>
    );
  return (
    <MsalProvider instance={getMsal()}>
      <Gate>{children}</Gate>
      <Toaster position="bottom-right" richColors closeButton />
    </MsalProvider>
  );
}
