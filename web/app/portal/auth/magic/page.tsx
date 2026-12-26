"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import AuthCard from "@/components/AuthCard";
import { Alert, Spinner } from "@/components/ui";
import { verifyMagic } from "@/lib/clientAuth";

/** Magic links carry the token in the URL fragment, which never reaches a server log. */
export default function Magic() {
  const router = useRouter();
  const [msg, setMsg] = useState("");
  const done = useRef(false);
  useEffect(() => {
    if (done.current) return;
    done.current = true;
    const token =
      new URLSearchParams(window.location.hash.slice(1)).get("t") ?? "";
    window.history.replaceState(null, "", window.location.pathname);
    if (!token) {
      setMsg("This sign-in link is incomplete. Request a new one.");
      return;
    }
    verifyMagic(token)
      .then(() => router.replace("/portal"))
      .catch((e: Error) => setMsg(e.message));
  }, [router]);
  return (
    <AuthCard>
      {msg ? (
        <>
          <Alert tone="bad">{msg}</Alert>
          <Link
            href="/portal/login"
            className="mt-4 block text-center text-sm font-medium text-brand-700 hover:underline"
          >
            Back to client sign in
          </Link>
        </>
      ) : (
        <div className="flex items-center gap-3 text-sm text-slate-600">
          <Spinner /> Signing you in…
        </div>
      )}
    </AuthCard>
  );
}
