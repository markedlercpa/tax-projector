"use client";

import { CheckCheck, Lock, Search, Sparkles } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { usePlan } from "@/components/plan/PlanContext";
import StepPage from "@/components/plan/StepPage";
import {
  Badge,
  Card,
  GatedButton,
  Input,
  Select,
  Tabs,
  cx,
} from "@/components/ui";
import { get, post, put } from "@/lib/api";
import { friendly } from "@/lib/format";
import type { Account, Category } from "@/lib/types";

const SECTION_LABEL: Record<string, string> = {
  income: "Income",
  cogs: "Cost of goods sold",
  other_income: "Other income",
  expense: "Expenses",
  other_expense: "Other expense",
  balance_sheet: "Balance sheet",
};

export default function MappingPage() {
  const { status, base, refresh, canEdit } = usePlan();
  const [entityId, setEntityId] = useState(status.entities[0]?.id ?? "");
  const [rows, setRows] = useState<Account[]>([]);
  const [cats, setCats] = useState<Category[]>([]);
  const [filter, setFilter] = useState<"unmapped" | "all">("unmapped");
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState("");
  const ent = status.entities.find((e) => e.id === entityId);
  const lb = ent?.latest_batch;

  const load = useCallback(async () => {
    if (!entityId) return;
    const [a, c] = await Promise.all([
      get<Account[]>(`${base}/entities/${entityId}/accounts`),
      get<Category[]>("/tax-categories"),
    ]);
    setRows(a);
    setCats(c);
  }, [base, entityId]);
  useEffect(() => {
    load().catch((e: unknown) => toast.error(friendly(e)));
  }, [load]);

  const grouped = useMemo(() => {
    const g: Record<string, Category[]> = {};
    for (const c of cats) (g[c.pl_section] ??= []).push(c);
    return g;
  }, [cats]);
  const catName = useMemo(
    () => Object.fromEntries(cats.map((c) => [c.code, c.name])),
    [cats],
  );
  const unmapped = rows.filter((r) => !r.tax_category_code).length;
  const withSuggestion = rows.filter(
    (r) => !r.tax_category_code && r.suggested_category_code,
  ).length;
  const mapped = rows.length - unmapped;
  const shown = rows.filter(
    (r) =>
      (filter === "all" || !r.tax_category_code) &&
      r.name.toLowerCase().includes(q.trim().toLowerCase()),
  );

  async function setCategory(a: Account, code: string) {
    setRows((rs) =>
      rs.map((r) =>
        r.id === a.id ? { ...r, tax_category_code: code || null } : r,
      ),
    );
    try {
      await put(`${base}/entities/${entityId}/accounts/${a.id}`, {
        tax_category_code: code || null,
      });
      void refresh();
    } catch (e) {
      toast.error(friendly(e));
      void load();
    }
  }

  async function act(key: string, fn: () => Promise<unknown>, ok: string) {
    setBusy(key);
    try {
      await fn();
      toast.success(ok);
      await Promise.all([load(), refresh()]);
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy("");
    }
  }

  const committed = lb?.status === "committed";
  const commitReason = !canEdit
    ? "Your role cannot commit books."
    : !lb || lb.status === "queued"
      ? "Add books first."
      : committed
        ? "These books are already committed."
        : !lb.balanced
          ? "The trial balance does not balance. Pull again in Books."
          : unmapped > 0
            ? `${unmapped} account${unmapped === 1 ? "" : "s"} still unmapped.`
            : undefined;

  return (
    <StepPage step="mapping">
      {status.entities.length > 1 && (
        <Tabs
          value={entityId}
          onChange={setEntityId}
          items={status.entities.map((e) => ({
            value: e.id,
            label: (
              <>
                {e.name}
                {e.latest_batch?.unmapped ? (
                  <Badge tone="warn">{e.latest_batch.unmapped}</Badge>
                ) : null}
              </>
            ),
          }))}
        />
      )}

      <Card>
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="min-w-[220px] flex-1">
            <div className="flex items-baseline justify-between text-sm">
              <span className="font-medium">
                {mapped} of {rows.length} accounts mapped
              </span>
              {committed ? (
                <Badge tone="good">Committed</Badge>
              ) : unmapped > 0 ? (
                <Badge tone="warn">{unmapped} to map</Badge>
              ) : (
                <Badge tone="good">All mapped</Badge>
              )}
            </div>
            <div
              className="mt-2 h-2 overflow-hidden rounded-full bg-slate-100"
              aria-hidden
            >
              <div
                className="h-full rounded-full bg-brand-500 transition-all"
                style={{
                  width: `${rows.length ? (mapped / rows.length) * 100 : 0}%`,
                }}
              />
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <GatedButton
              variant="secondary"
              reason={
                !canEdit
                  ? "Your role cannot map accounts."
                  : withSuggestion === 0
                    ? "No suggestions to accept."
                    : undefined
              }
              loading={busy === "accept"}
              icon={<Sparkles className="h-4 w-4" />}
              onClick={() =>
                void act(
                  "accept",
                  () =>
                    post(
                      `${base}/entities/${entityId}/accounts/accept-suggestions`,
                      { accept_suggestions: true },
                    ),
                  "Suggestions accepted. Review them before committing.",
                )
              }
            >
              Accept {withSuggestion || ""} suggestions
            </GatedButton>
            <GatedButton
              reason={commitReason}
              loading={busy === "commit"}
              icon={
                committed ? (
                  <Lock className="h-4 w-4" />
                ) : (
                  <CheckCheck className="h-4 w-4" />
                )
              }
              onClick={() =>
                lb &&
                void act(
                  "commit",
                  () => post(`${base}/batches/${lb.id}/commit`),
                  "Books committed.",
                )
              }
            >
              {committed ? "Committed" : "Commit books"}
            </GatedButton>
          </div>
        </div>
      </Card>

      <Card padded={false}>
        <div className="flex flex-wrap items-center gap-3 border-b border-slate-100 p-3">
          <div className="relative w-full max-w-xs">
            <Search
              className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400"
              aria-hidden
            />
            <Input
              aria-label="Search accounts"
              placeholder="Search accounts"
              className="pl-9"
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
          </div>
          <div
            className="inline-flex rounded-md border border-slate-300 p-0.5 text-sm"
            role="group"
            aria-label="Filter accounts"
          >
            {(["unmapped", "all"] as const).map((f) => (
              <button
                key={f}
                aria-pressed={filter === f}
                onClick={() => setFilter(f)}
                className={cx(
                  "rounded px-3 py-1",
                  filter === f
                    ? "bg-slate-900 text-white"
                    : "text-slate-600 hover:bg-slate-100",
                )}
              >
                {f === "unmapped"
                  ? `Unmapped (${unmapped})`
                  : `All (${rows.length})`}
              </button>
            ))}
          </div>
        </div>
        <div className="max-h-[60vh] overflow-y-auto">
          <table className="table-base">
            <thead className="sticky top-0 z-10">
              <tr>
                <th>Account</th>
                <th>Type</th>
                <th className="w-[38%]">Tax category</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((a) => {
                const suggestion =
                  !a.tax_category_code && a.suggested_category_code;
                return (
                  <tr
                    key={a.id}
                    className={cx(!a.tax_category_code && "bg-amber-50/40")}
                  >
                    <td>
                      <span className="font-medium">{a.name}</span>
                      {!a.active && (
                        <span className="ml-2 text-xs text-slate-400">
                          Inactive
                        </span>
                      )}
                    </td>
                    <td className="text-slate-500">{a.acct_type}</td>
                    <td>
                      <Select
                        aria-label={`Tax category for ${a.name}`}
                        disabled={!canEdit || committed}
                        value={a.tax_category_code ?? ""}
                        onChange={(e) => void setCategory(a, e.target.value)}
                        className={cx(
                          !a.tax_category_code && "border-amber-300",
                        )}
                      >
                        <option value="">Unmapped</option>
                        {Object.entries(grouped).map(([section, list]) => (
                          <optgroup
                            key={section}
                            label={SECTION_LABEL[section] ?? section}
                          >
                            {list.map((c) => (
                              <option key={c.code} value={c.code}>
                                {c.name}
                              </option>
                            ))}
                          </optgroup>
                        ))}
                      </Select>
                      {suggestion && (
                        <button
                          className="mt-1 text-xs text-brand-700 hover:underline disabled:text-slate-400"
                          disabled={!canEdit}
                          onClick={() =>
                            void setCategory(a, a.suggested_category_code!)
                          }
                        >
                          Use suggestion: {catName[a.suggested_category_code!]}
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
              {shown.length === 0 && (
                <tr>
                  <td
                    colSpan={3}
                    className="py-8 text-center text-sm text-slate-500"
                  >
                    {filter === "unmapped" && unmapped === 0
                      ? "Every account is mapped."
                      : "No accounts match."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Card>
      {committed && (
        <p className="text-xs text-slate-500">
          Committed books are locked. Pull again in Books to change mappings for
          a new batch.
        </p>
      )}
    </StepPage>
  );
}
