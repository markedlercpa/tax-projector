"use client";

import { EventType, type AuthenticationResult } from "@azure/msal-browser";
import { MsalProvider, useIsAuthenticated, useMsal } from "@azure/msal-react";
import { useEffect, useState } from "react";
import { apiScope, getMsal, msalConfigured } from "@/lib/msal";
import Shell from "@/components/Shell";

function Gate({ children }: { children: React.ReactNode }) {
  const authed = useIsAuthenticated();
  const { instance, inProgress } = useMsal();
  if (authed) return <Shell>{children}</Shell>;
  return (
    <main>
      <h1>Edler Zain Tax Planning</h1>
      <p>Sign in with your Edler Zain Microsoft account.</p>
      <button
        disabled={inProgress !== "none"}
        onClick={() => instance.loginRedirect({ scopes: [apiScope] })}
      >
        Sign in with Microsoft
      </button>
    </main>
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
      <main>
        <h1>Edler Zain Tax Planning</h1>
        <p className="error">
          Sign-in is not configured. Set NEXT_PUBLIC_ENTRA_TENANT_ID, NEXT_PUBLIC_ENTRA_CLIENT_ID and
          NEXT_PUBLIC_API_SCOPE, then rebuild.
        </p>
      </main>
    );
  }
  if (!ready) return <main className="muted">Loading</main>;
  return (
    <MsalProvider instance={getMsal()}>
      <Gate>{children}</Gate>
    </MsalProvider>
  );
}
