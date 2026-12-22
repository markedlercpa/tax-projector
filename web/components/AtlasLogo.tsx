import { cx } from "@/components/ui";

/** Edler Zain wordmark, a hairline divider, then the Atlas name. */
export default function AtlasLogo({ size = "md" }: { size?: "md" | "lg" }) {
  const lg = size === "lg";
  return (
    <span className="flex items-center gap-3">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src="/edler-zain-wordmark.png"
        alt="Edler Zain"
        width={lg ? 131 : 107}
        height={lg ? 22 : 18}
        className={cx("block w-auto", lg ? "h-[22px]" : "h-[18px]")}
      />
      <span aria-hidden className="h-5 w-px bg-slate-300" />
      <span
        className={cx(
          "font-semibold tracking-[-0.02em] text-brand-600",
          lg ? "text-2xl" : "text-xl",
        )}
      >
        Atlas
      </span>
    </span>
  );
}
