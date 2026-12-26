import { cx } from "@/components/ui";

/** Edler Zain compact logo, a hairline divider, then the Gameplan name. */
export default function AppLogo({ size = "md" }: { size?: "md" | "lg" }) {
  const lg = size === "lg";
  return (
    <span className="flex items-center gap-3">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src="/edler-zain-logo.svg"
        alt="Edler Zain"
        width={lg ? 105 : 82}
        height={lg ? 36 : 28}
        className={cx("block w-auto", lg ? "h-9" : "h-7")}
      />
      <span
        aria-hidden
        className={cx("w-px bg-slate-300", lg ? "h-8" : "h-6")}
      />
      <span
        className={cx(
          "font-semibold tracking-[-0.02em] text-brand-600",
          lg ? "text-2xl" : "text-xl",
        )}
      >
        Gameplan
      </span>
    </span>
  );
}
