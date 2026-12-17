"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { del, get, post } from "@/lib/api";
import type { Member, Workspace } from "@/lib/types";

export default function TeamPage() {
  const { tenantId } = useParams<{ tenantId: string }>();
  const base = `/t/${tenantId}`;
  const [ws, setWs] = useState<Workspace | null>(null);
  const [rows, setRows] = useState<Member[]>([]);
  const [form, setForm] = useState({ email: "", display_name: "", plan_role: "preparer" });
  const [error, setError] = useState("");
  const load = useCallback(() => {
    Promise.all([get<Workspace>(base), get<Member[]>(`${base}/members`)])
      .then(([w, m]) => {
        setWs(w);
        setRows(m);
      })
      .catch((e: Error) => setError(e.message));
  }, [base]);
  useEffect(load, [load]);

  async function add(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      await post(`${base}/members`, form);
      setForm({ ...form, email: "", display_name: "" });
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function remove(id: string) {
    setError("");
    try {
      await del(`${base}/members/${id}`);
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <>
      <div className="crumbs">
        <Link href="/">Client workspaces</Link> / <Link href={base}>{ws?.name}</Link>
      </div>
      <h1>Team</h1>
      <p className="muted">
        Partners and Admins can open every workspace. Managers, Preparers and Viewers need to be on the team.
      </p>
      {error && <p className="error">{error}</p>}
      <table className="list">
        <thead>
          <tr>
            <th>Email</th>
            <th>Name</th>
            <th>Plan role</th>
            <th>Signed in</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {rows.map((m) => (
            <tr key={m.id}>
              <td>{m.email}</td>
              <td>{m.display_name}</td>
              <td>{m.plan_role}</td>
              <td>{m.linked ? "Yes" : "Not yet"}</td>
              <td>
                {ws?.can.manage_team && (
                  <button className="secondary" onClick={() => remove(m.id)}>
                    Remove
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {ws?.can.manage_team && (
        <form className="inline card" style={{ marginTop: 14 }} onSubmit={add}>
          <label>
            Email
            <input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} required />
          </label>
          <label>
            Name
            <input value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} />
          </label>
          <label>
            Plan role
            <select value={form.plan_role} onChange={(e) => setForm({ ...form, plan_role: e.target.value })}>
              <option value="partner">Partner</option>
              <option value="manager">Manager</option>
              <option value="preparer">Preparer</option>
              <option value="viewer">Viewer</option>
            </select>
          </label>
          <button type="submit">Add member</button>
        </form>
      )}
    </>
  );
}
