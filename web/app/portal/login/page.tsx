"use client";

import { Mail } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import AuthCard from "@/components/AuthCard";
import { Alert, Button, Spinner } from "@/components/ui";
import {
  providerStart,
  requestEmail,
  signInOptions,
  verifyCode,
  type SignInOptions,
} from "@/lib/clientAuth";

const ERRORS: Record<string, string> = {
  expired: "That sign-in took too long or was interrupted. Try again.",
  provider: "We could not finish signing you in with that account. Try again.",
  unverified:
    "That account did not share a verified email address. Try another option.",
};

function GoogleMark() {
  return (
    <svg viewBox="0 0 24 24" className="h-4 w-4" aria-hidden>
      <path
        fill="#4285F4"
        d="M23.5 12.3c0-.8-.1-1.6-.2-2.3H12v4.4h6.5a5.6 5.6 0 0 1-2.4 3.6v3h3.9c2.3-2.1 3.5-5.2 3.5-8.7z"
      />
      <path
        fill="#34A853"
        d="M12 24c3.2 0 6-1.1 7.9-2.9l-3.9-3c-1.1.7-2.4 1.2-4 1.2-3.1 0-5.7-2.1-6.6-4.9h-4v3.1A12 12 0 0 0 12 24z"
      />
      <path
        fill="#FBBC05"
        d="M5.4 14.4a7.2 7.2 0 0 1 0-4.7V6.6h-4a12 12 0 0 0 0 10.8l4-3z"
      />
      <path
        fill="#EA4335"
        d="M12 4.8c1.8 0 3.3.6 4.6 1.8l3.4-3.4A12 12 0 0 0 1.4 6.6l4 3.1C6.3 6.9 8.9 4.8 12 4.8z"
      />
    </svg>
  );
}

function MicrosoftMark() {
  return (
    <svg viewBox="0 0 24 24" className="h-4 w-4" aria-hidden>
      <path fill="#F25022" d="M1 1h10.5v10.5H1z" />
      <path fill="#7FBA00" d="M12.5 1H23v10.5H12.5z" />
      <path fill="#00A4EF" d="M1 12.5h10.5V23H1z" />
      <path fill="#FFB900" d="M12.5 12.5H23V23H12.5z" />
    </svg>
  );
}

function ClientLogin() {
  const router = useRouter();
  const error = useSearchParams().get("error") ?? "";
  const [opts, setOpts] = useState<SignInOptions | null>(null);
  const [email, setEmail] = useState("");
  const [step, setStep] = useState<"start" | "link" | "code">("start");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(ERRORS[error] ?? "");

  useEffect(() => {
    signInOptions()
      .then(setOpts)
      .catch(() => setOpts({ google: false, microsoft: false, email: false }));
  }, []);

  async function send(kind: "link" | "code") {
    setMsg("");
    setBusy(true);
    try {
      await requestEmail(email.trim(), kind);
      setStep(kind);
    } catch (e) {
      setMsg((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function submitCode(e: React.FormEvent) {
    e.preventDefault();
    setMsg("");
    setBusy(true);
    try {
      await verifyCode(email.trim(), code);
      router.replace("/portal");
    } catch (err) {
      setMsg((err as Error).message);
      setBusy(false);
    }
  }

  if (!opts)
    return (
      <AuthCard>
        <Spinner />
      </AuthCard>
    );

  const none = !opts.google && !opts.microsoft && !opts.email;
  return (
    <AuthCard
      footer={
        <>
          Edler Zain team?{" "}
          <Link href="/" className="font-medium text-brand-700 hover:underline">
            Team sign in
          </Link>
        </>
      }
    >
      <h1 className="text-lg font-semibold">Client sign in</h1>
      <p className="mt-1 text-sm text-slate-500">
        Use the email address Edler Zain invited.
      </p>
      {msg && (
        <div className="mt-4">
          <Alert tone="bad">{msg}</Alert>
        </div>
      )}
      {none && (
        <div className="mt-4">
          <Alert tone="warn">
            Client sign-in is being set up. Contact your Edler Zain team.
          </Alert>
        </div>
      )}

      {step === "start" && (
        <>
          <div className="mt-6 space-y-2">
            {opts.google && (
              <a
                href={providerStart("google")}
                className="flex w-full items-center justify-center gap-2 rounded-md border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-800 hover:bg-slate-50"
              >
                <GoogleMark /> Continue with Google
              </a>
            )}
            {opts.microsoft && (
              <a
                href={providerStart("microsoft")}
                className="flex w-full items-center justify-center gap-2 rounded-md border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-800 hover:bg-slate-50"
              >
                <MicrosoftMark /> Continue with Microsoft
              </a>
            )}
          </div>
          {opts.email && (
            <>
              {(opts.google || opts.microsoft) && (
                <div className="my-5 flex items-center gap-3 text-xs text-slate-400">
                  <span className="h-px flex-1 bg-slate-200" /> or use your
                  email
                  <span className="h-px flex-1 bg-slate-200" />
                </div>
              )}
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void send("link");
                }}
              >
                <label htmlFor="email" className="text-sm font-medium">
                  Email
                </label>
                <input
                  id="email"
                  type="email"
                  autoComplete="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
                />
                <Button
                  type="submit"
                  className="mt-3 w-full"
                  loading={busy}
                  icon={<Mail className="h-4 w-4" />}
                >
                  Email me a sign-in link
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  className="mt-2 w-full"
                  disabled={busy || !email.includes("@")}
                  onClick={() => void send("code")}
                >
                  Email me a code instead
                </Button>
              </form>
            </>
          )}
        </>
      )}

      {step === "link" && (
        <div className="mt-6 text-sm">
          <p>
            If <strong>{email}</strong> has access, a sign-in link is on its
            way. It works once and expires in 15 minutes.
          </p>
          <Button
            variant="ghost"
            className="mt-4 w-full"
            onClick={() => setStep("start")}
          >
            Use a different option
          </Button>
        </div>
      )}

      {step === "code" && (
        <form className="mt-6" onSubmit={submitCode}>
          <p className="text-sm">
            If <strong>{email}</strong> has access, we sent a 6-digit code. It
            expires in 15 minutes.
          </p>
          <label htmlFor="code" className="mt-4 block text-sm font-medium">
            Code
          </label>
          <input
            id="code"
            inputMode="numeric"
            autoComplete="one-time-code"
            pattern="\d{6}"
            maxLength={6}
            required
            value={code}
            onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
            className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-center text-lg tracking-[0.4em] focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
          />
          <Button type="submit" className="mt-3 w-full" loading={busy}>
            Sign in
          </Button>
          <Button
            type="button"
            variant="ghost"
            className="mt-2 w-full"
            onClick={() => setStep("start")}
          >
            Use a different option
          </Button>
        </form>
      )}
    </AuthCard>
  );
}

export default function Page() {
  return (
    <Suspense>
      <ClientLogin />
    </Suspense>
  );
}
