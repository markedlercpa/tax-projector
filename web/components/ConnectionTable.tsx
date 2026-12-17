"use client";

import { dateTime } from "@/lib/format";
import type { Connection } from "@/lib/types";

export default function ConnectionTable({ rows }: { rows: Connection[] }) {
  return (
    <table className="list">
      <thead>
        <tr>
          <th>Entity</th>
          <th>Company</th>
          <th>Realm</th>
          <th>Connected by</th>
          <th>Connected on</th>
          <th>Last sync</th>
          <th>Status</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((c) => (
          <tr key={c.id}>
            <td>{c.entity_name}</td>
            <td>{c.company_name}</td>
            <td>{c.realm_id}</td>
            <td>{c.connected_by}</td>
            <td>{dateTime(c.connected_on)}</td>
            <td>{dateTime(c.last_sync_at) || "never"}</td>
            <td>
              <span className={`tag ${c.status === "connected" ? "good" : "bad"}`}>{c.status.replace("_", " ")}</span>
              {c.last_error && <div className="muted">{c.last_error}</div>}
            </td>
          </tr>
        ))}
        {rows.length === 0 && (
          <tr>
            <td colSpan={7} className="muted">
              No connections yet.
            </td>
          </tr>
        )}
      </tbody>
    </table>
  );
}
