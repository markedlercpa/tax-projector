import AppLogo from "@/components/AppLogo";

/** The centered card every sign-in screen uses. */
export default function AuthCard({
  children,
  footer,
}: {
  children: React.ReactNode;
  footer?: React.ReactNode;
}) {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-slate-50 px-4 py-10">
      <div className="w-full max-w-sm rounded-xl border border-slate-200 bg-white p-8 shadow-card">
        <div className="mb-6">
          <AppLogo size="lg" />
        </div>
        {children}
      </div>
      {footer && (
        <div className="mt-4 text-center text-sm text-slate-500">{footer}</div>
      )}
      <p className="mt-8 text-center text-xs text-slate-400">
        Edler Zain, 11200 Rockville Pike, Suite 250, North Bethesda, MD 20852 ·
        301-652-8590
      </p>
    </main>
  );
}
