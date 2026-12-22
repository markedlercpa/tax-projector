"use client";

import { shortDate } from "@/lib/finance";
import { usd } from "@/lib/format";

/** Ending cash by week as bars, with the minimum cash floor as a dashed line. */
export default function CashChart({
  ends,
  ending,
  minCash,
}: {
  ends: string[];
  ending: string[];
  minCash: string;
}) {
  const vals = ending.map(Number);
  const floor = Number(minCash) || 0;
  const hi = Math.max(...vals, floor, 1);
  const lo = Math.min(...vals, 0);
  const W = 760;
  const H = 200;
  const pad = { l: 64, r: 8, t: 10, b: 24 };
  const iw = W - pad.l - pad.r;
  const ih = H - pad.t - pad.b;
  const y = (v: number) => pad.t + ((hi - v) / (hi - lo || 1)) * ih;
  const bw = iw / vals.length;
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      className="h-52 w-full"
      role="img"
      aria-label="Ending cash by week"
    >
      {[hi, (hi + lo) / 2, lo].map((t) => (
        <g key={t}>
          <line
            x1={pad.l}
            x2={W - pad.r}
            y1={y(t)}
            y2={y(t)}
            stroke="#e2e8f0"
          />
          <text
            x={pad.l - 6}
            y={y(t) + 4}
            textAnchor="end"
            fontSize="10"
            fill="#64748b"
          >
            {usd(t)}
          </text>
        </g>
      ))}
      {vals.map((v, i) => {
        const top = Math.min(y(v), y(0));
        const h = Math.abs(y(v) - y(0));
        return (
          <g key={i}>
            <rect
              x={pad.l + i * bw + bw * 0.15}
              y={top}
              width={bw * 0.7}
              height={Math.max(h, 1)}
              rx={2}
              fill={v < floor ? "#e11d48" : "#2563eb"}
            >
              <title>{`Week ${i + 1} (${ends[i]}): ${usd(v)}`}</title>
            </rect>
            <text
              x={pad.l + i * bw + bw / 2}
              y={H - 8}
              textAnchor="middle"
              fontSize="10"
              fill="#64748b"
            >
              {shortDate(ends[i] ?? "")}
            </text>
          </g>
        );
      })}
      {floor > 0 && (
        <line
          x1={pad.l}
          x2={W - pad.r}
          y1={y(floor)}
          y2={y(floor)}
          stroke="#f59e0b"
          strokeDasharray="5 4"
          strokeWidth={1.5}
        >
          <title>{`Minimum cash ${usd(floor)}`}</title>
        </line>
      )}
    </svg>
  );
}
