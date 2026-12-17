"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/Shell";
import { get, post } from "@/lib/api";
import { dateTime } from "@/lib/format";
import type { Tenant } from "@/lib/types";

export default function Workspaces() {
  const me = useMe();
  const [rows, setRows] = useState<Tenant[]>([]);
  const [name, setName] = useState("");
  const [ignition, setIgnition] = useState("");
  const [error, setError] = useState("");
  const load = useCallback(() => {
    get<Tenant[]>("/tenants").then(setRows).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);
  const canCreate = me?.permissions.includes("create_workspace");

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      await post("/tenants", { name, ignition_link: ignition });
      setName("");
      setIgnition("");
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <>
      <h1>Client workspaces</h1>
      {error && <p className="error">{error}</p>}
      <table className="list">
        <thead>
          <tr>
            <th>Workspace</th>
            <th>Ignition link</th>
            <th>Created</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((t) => (
            <tr key={t.id}>
              <td>
                <Link href={`/t/${t.id}`}>{t.name}</Link>
              </td>
              <td>{t.ignition_link}</td>
              <td>{dateTime(t.created_at)}</td>
            </tr>
          ))}
          {rows.length === 0 && (
            <tr>
              <td colSpan={3} className="muted">
                No workspaces you can see.
              </td>
            </tr>
          )}
        </tbody>
      </table>
      {canCreate && (
        <div className="card" style={{ marginTop: 16 }}>
          <h2>Create workspace</h2>
          <form className="inline" onSubmit={create}>
            <label>
              Name
              <input value={name} onChange={(e) => setName(e.target.value)} required />
            </label>
            <label>
              Ignition link
              <input value={ignition} onChange={(e) => setIgnition(e.target.value)} />
            </label>
            <button type="submit">Create</button>
          </form>
        </div>
      )}
    </>
  );
}
