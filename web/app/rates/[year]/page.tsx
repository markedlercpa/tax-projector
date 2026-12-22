"use client";

import { ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { useMe } from "@/components/AppShell";
import {
  Alert,
  Badge,
  Button,
  Card,
  GatedButton,
  Modal,
  PageHeader,
  Spinner,
} from "@/components/ui";
import { get, post } from "@/lib/api";
import { dateTime, friendly } from "@/lib/format";

type RateRow = {
  rate_key: string;
  filing_status: string;
  seq: number;
  threshold: string | null;
  rate: string | null;
  amount: string | null;
  authority: string;
  verified: boolean;
  verified_at: string | null;
};
type RateTable = { tax_year: number; verified: boolean; rows: RateRow[] };

const KEY_LABEL: Record<string, string> = {
  ordinary_bracket: "Ordinary income brackets",
  standard_deduction: "Standard deduction",
  qbi_threshold: "QBI threshold (Sec. 199A)",
  qbi_rate: "QBI deduction rate (Sec. 199A)",
  meals_disallowed_pct: "Meals disallowed share (Sec. 274(n))",
  entertainment_disallowed_pct: "Entertainment disallowed share (Sec. 274(a))",
  corp_rate: "Corporate income tax rate (Sec. 11(b))",
  se_net_earnings_factor:
    "Net earnings from self-employment factor (Sec. 1402(a)(12))",
  se_ss_rate: "Self-employment Social Security rate (Sec. 1401(a))",
  se_medicare_rate: "Self-employment Medicare rate (Sec. 1401(b)(1))",
  ss_wage_base: "Social Security wage base (Sec. 1402(b)(1))",
  se_minimum_net_earnings: "Minimum net earnings for SE tax (Sec. 1402(b)(2))",
  se_tax_deduction_pct: "Deductible share of SE tax (Sec. 164(f))",
};
const FS_LABEL: Record<string, string> = {
  mfj: "Married filing jointly",
  single: "Single",
  all: "All",
};

const label = (k: string) =>
  KEY_LABEL[k] ?? k.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
const num = (v: string | null) =>
  v == null
    ? ""
    : Number(v).toLocaleString("en-US", { maximumFractionDigits: 2 });
const pctOf = (v: string | null) =>
  v == null
    ? ""
    : `${(Number(v) * 100).toLocaleString("en-US", { maximumFractionDigits: 3 })}%`;

export default function RatesPage() {
  const { year } = useParams<{ year: string }>();
  const me = useMe();
  const [data, setData] = useState<RateTable | null>(null);
  const [error, setError] = useState("");
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [checked, setChecked] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setData(await get<RateTable>(`/rates/${year}`));
    } catch (e) {
      setError(friendly(e));
    }
  }, [year]);
  useEffect(() => void load(), [load]);

  const groups = useMemo(() => {
    const m = new Map<string, RateRow[]>();
    for (const r of data?.rows ?? []) {
      const k = `${r.rate_key}|${r.filing_status}`;
      m.set(k, [...(m.get(k) ?? []), r]);
    }
    return [...m.entries()];
  }, [data]);

  const isPartner = me?.roles.includes("Partner") ?? false;
  const verifiedAt = data?.rows.find((r) => r.verified_at)?.verified_at;

  async function verify() {
    setBusy(true);
    try {
      await post(`/rates/${year}/verify`);
      toast.success(`${year} rate table marked verified.`);
      setConfirmOpen(false);
      setChecked(false);
      await load();
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-6xl space-y-6 px-4 py-8 sm:px-6">
      <nav className="text-xs text-slate-500">
        <Link href="/" className="hover:text-slate-800">
          Clients
        </Link>{" "}
        / Rate tables
      </nav>
      <PageHeader
        title={`${year} federal rate table`}
        description="Every calculation reads these values. A Partner checks each one against the authority shown, then marks the table verified."
        actions={
          data && !data.verified ? (
            <GatedButton
              reason={
                isPartner
                  ? undefined
                  : "Only a Partner can verify the rate table."
              }
              icon={<ShieldCheck className="h-4 w-4" />}
              onClick={() => setConfirmOpen(true)}
            >
              Mark verified
            </GatedButton>
          ) : undefined
        }
      />
      {error && <Alert tone="bad">{error}</Alert>}
      {!data && !error && <Spinner />}
      {data &&
        (data.verified ? (
          <Alert tone="good" title="Verified">
            Verified {verifiedAt ? dateTime(verifiedAt) : ""}. Results no longer
            carry the unverified warning.
          </Alert>
        ) : (
          <Alert tone="warn" title="Unverified">
            Results show a draft warning until a Partner verifies this table.
          </Alert>
        ))}
      {data && data.rows.length === 0 && (
        <Alert tone="info">No rate table for {year}.</Alert>
      )}
      {groups.map(([k, rows]) => {
        const first = rows[0];
        if (!first) return null;
        return (
          <Card key={k}>
            <div className="flex items-center justify-between border-b border-slate-100 px-5 py-3">
              <div>
                <h2 className="text-sm font-semibold">
                  {label(first.rate_key)}
                </h2>
                <p className="text-xs text-slate-500">
                  {FS_LABEL[first.filing_status] ??
                    (first.filing_status || "All filers")}
                </p>
              </div>
              <Badge tone={rows.every((r) => r.verified) ? "good" : "warn"}>
                {rows.every((r) => r.verified) ? "Verified" : "Unverified"}
              </Badge>
            </div>
            <table className="table-base">
              <thead>
                <tr>
                  <th>Threshold</th>
                  <th>Rate</th>
                  <th>Amount</th>
                  <th>Authority</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.seq}>
                    <td className="num">{num(r.threshold)}</td>
                    <td className="num">{pctOf(r.rate)}</td>
                    <td className="num">{num(r.amount)}</td>
                    <td className="text-slate-600">{r.authority}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        );
      })}
      <Modal
        open={confirmOpen}
        onOpenChange={(o) => {
          setConfirmOpen(o);
          if (!o) setChecked(false);
        }}
        title={`Verify the ${year} rate table`}
        description="This is recorded in the audit log under your name."
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmOpen(false)}>
              Cancel
            </Button>
            <Button
              disabled={!checked}
              loading={busy}
              onClick={() => void verify()}
            >
              Mark verified
            </Button>
          </>
        }
      >
        <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            className="mt-1"
            checked={checked}
            onChange={(e) => setChecked(e.target.checked)}
          />
          <span>
            I compared every value on this page to the authority shown and they
            match.
          </span>
        </label>
      </Modal>
    </div>
  );
}
