"use client";

import { money } from "@/lib/format";
import type { TraceLine } from "@/lib/types";

/** Calculation trace: each computed line with its value, rule, authority and inputs. */
export default function Trace({ lines }: { lines: TraceLine[] }) {
  if (lines.length === 0)
    return <p className="text-sm text-slate-500">No trace for this line.</p>;
  return (
    <ol className="space-y-2">
      {lines.map((t, i) => (
        <li
          key={t.key}
          className="rounded-lg border border-slate-200 px-4 py-3"
        >
          <div className="flex items-baseline justify-between gap-3">
            <p className="text-sm font-medium">
              <span className="mr-2 text-xs text-slate-400">{i + 1}</span>
              {t.label}
            </p>
            <p className="text-sm font-semibold tabular-nums">
              {money(t.value)}
            </p>
          </div>
          {t.rule && <p className="mt-1 text-xs text-slate-600">{t.rule}</p>}
          {t.authority && (
            <p className="mt-0.5 text-xs text-slate-500">
              Authority: {t.authority}
            </p>
          )}
          {Object.keys(t.inputs).length > 0 && (
            <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-0.5 rounded-md bg-slate-50 px-3 py-2 text-xs">
              {Object.entries(t.inputs).map(([k, v]) => (
                <div key={k} className="contents">
                  <dt className="text-slate-500">{k.replaceAll("_", " ")}</dt>
                  <dd className="text-right tabular-nums text-slate-700">
                    {v}
                  </dd>
                </div>
              ))}
            </dl>
          )}
        </li>
      ))}
    </ol>
  );
}
