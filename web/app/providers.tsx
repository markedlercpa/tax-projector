"use client";

import { EventType, type AuthenticationResult } from "@azure/msal-browser";
import { MsalProvider, useIsAuthenticated, useMsal } from "@azure/msal-react";
import { Calculator } from "lucide-react";
import { useEffect, useState } from "react";
import { Toaster } from "sonner";
import AppShell from "@/components/AppShell";
import { Alert, Button, Spinner } from "@/components/ui";
import { apiScope, getMsal, msalConfigured } from "@/lib/msal";

function Splash({ children }: { children: React.ReactNode }) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-gradient-to-b from-slate-50 to-brand-50/40 px-4">
      <div className="w-full max-w-sm rounded-xl border border-slate-200 bg-white p-8 shadow-card">
        <div className="mb-6 flex items-center gap-2">
          <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-brand-600 text-white">
            <Calculator className="h-5 w-5" aria-hidden />
          </span>
          <div>
            <p className="text-sm font-semibold">Edler Zain</p>
            <p className="text-xs text-slate-500">Tax Planning</p>
          </div>
        </div>
        {children}
      </div>
    </main>
  );
}

function Gate({ children }: { children: React.ReactNode }) {
  const authed = useIsAuthenticated();
  const { instance, inProgress } = useMsal();
  if (authed) return <AppShell>{children}</AppShell>;
  return (
    <Splash>
      <h1 className="text-lg font-semibold">Sign in</h1>
      <p className="mt-1 text-sm text-slate-500">
        Use your Edler Zain Microsoft account.
      </p>
      <Button
        className="mt-6 w-full"
        loading={inProgress !== "none"}
        onClick={() => instance.loginRedirect({ scopes: [apiScope] })}
      >
        Sign in with Microsoft
      </Button>
    </Splash>
  );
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
