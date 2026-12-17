"use client";

import { useMsal } from "@azure/msal-react";
import Link from "next/link";
import { createContext, useContext, useEffect, useState } from "react";
import { get } from "@/lib/api";
import type { Me } from "@/lib/types";

const MeContext = createContext<Me | null>(null);
export const useMe = () => useContext(MeContext);

export default function Shell({ children }: { children: React.ReactNode }) {
  const { instance, accounts } = useMsal();
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    get<Me>("/me").then(setMe).catch((e: Error) => setError(e.message));
  }, []);
  return (
    <MeContext.Provider value={me}>
      <header className="top">
        <Link className="brand" href="/">
          Edler Zain Tax Planning
        </Link>
        <div className="row">
          <span className="muted">
            {me?.name || accounts[0]?.name} {me ? `(${me.roles.join(", ") || "no app role"})` : ""}
          </span>
          <a href="mailto:mark@edlerzain.com?subject=Tax%20Planning%20support">Support</a>
          <button className="secondary" onClick={() => instance.logoutRedirect()}>
            Sign out
          </button>
        </div>
      </header>
      <main>
        {error && <p className="error">{error}</p>}
        {me && me.roles.length === 0 && (
          <p className="error">
            Your account has no Tax Planning role. Ask an Admin to assign one in Entra ID.
          </p>
        )}
        {children}
      </main>
    </MeContext.Provider>
  );
}
