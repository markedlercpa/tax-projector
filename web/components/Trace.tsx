"use client";

import { money } from "@/lib/format";
import type { TraceLine } from "@/lib/types";

export default function Trace({ lines }: { lines: TraceLine[] }) {
  return (
    <table className="list trace">
      <thead>
        <tr>
          <th>Line</th>
          <th className="num">Value</th>
          <th>Rule</th>
          <th>Authority</th>
          <th>Inputs</th>
        </tr>
      </thead>
      <tbody>
        {lines.map((t) => (
          <tr key={t.key}>
            <td>{t.label}</td>
            <td className="num">{money(t.value)}</td>
            <td>{t.rule}</td>
            <td>{t.authority}</td>
            <td>
              {Object.entries(t.inputs).map(([k, v]) => (
                <div key={k}>
                  {k}: {v}
                </div>
              ))}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
