"use client";

import { Check, Loader2, MessageSquare, RotateCcw, Send, Sparkles, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Alert, Badge, Button, cx } from "@/components/ui";
import { del, get, post } from "@/lib/api";
import { friendly } from "@/lib/format";
import type { AssistantItem, AssistantProposal, AssistantThread } from "@/lib/types";
import { usePlan } from "./PlanContext";

const STARTERS = [
  "Summarize this plan and the biggest open items.",
  "What planning inputs are missing for the owners?",
  "Compare reasonable compensation of $120,000, $150,000 and $180,000.",
];

/** Light formatting: paragraphs, "- " bullets and **bold**. No HTML from the model. */
function Rich({ text }: { text: string }) {
  const blocks = text.split(/\n{2,}/);
  const inline = (s: string) =>
    s.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
      part.startsWith("**") && part.endsWith("**") ? (
        <strong key={i}>{part.slice(2, -2)}</strong>
      ) : (
        <span key={i}>{part}</span>
      ),
    );
  return (
    <div className="space-y-2">
      {blocks.map((b, i) => {
        const lines = b.split("\n");
        if (lines.every((l) => /^\s*[-*] /.test(l))) {
          return (
            <ul key={i} className="list-disc space-y-1 pl-5">
              {lines.map((l, j) => (
                <li key={j}>{inline(l.replace(/^\s*[-*] /, ""))}</li>
              ))}
            </ul>
          );
        }
        return (
          <p key={i} className="whitespace-pre-wrap">
            {lines.map((l, j) => (
              <span key={j}>
                {inline(l.replace(/^#+ /, ""))}
                {j < lines.length - 1 && <br />}
              </span>
            ))}
          </p>
        );
      })}
    </div>
  );
}

const STATUS_TONE = { pending: "warn", applied: "good", rejected: "neutral", failed: "bad" } as const;
const STATUS_LABEL = { pending: "Waiting", applied: "Applied", rejected: "Rejected", failed: "Failed" };

function ProposalCard({
  p,
  canEdit,
  busy,
  onDecide,
}: {
  p: AssistantProposal;
  canEdit: boolean;
  busy: boolean;
  onDecide: (p: AssistantProposal, action: "apply" | "reject") => void;
}) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-3 shadow-sm">
      <div className="flex items-start justify-between gap-2">
        <p className="text-sm font-medium text-slate-900">
          Proposal {p.number}: {p.summary}
        </p>
        <Badge tone={STATUS_TONE[p.status]}>{STATUS_LABEL[p.status]}</Badge>
      </div>
      <table className="mt-2 w-full text-xs">
        <tbody>
          {p.changes.map((c, i) => (
            <tr key={i} className="border-t border-slate-100 align-top">
              <td className="py-1 pr-2 text-slate-600">{c.label}</td>
              {(c.before !== null || c.after !== null) && (
                <td className="whitespace-nowrap py-1 text-right tabular-nums">
                  {c.before !== null && <span className="text-slate-400 line-through">{c.before}</span>}
                  {c.before !== null && " "}
                  <span className="font-medium text-slate-900">{c.after ?? "remove"}</span>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      {p.status === "failed" && <p className="mt-2 text-xs text-rose-700">{p.error}</p>}
      {p.status === "pending" && (
        <div className="mt-3 flex gap-2">
          <Button
            size="sm"
            icon={<Check className="h-3.5 w-3.5" aria-hidden />}
            disabled={!canEdit || busy}
            title={canEdit ? "Make this change" : "Your role cannot make changes"}
            onClick={() => onDecide(p, "apply")}
          >
            Apply
          </Button>
          <Button size="sm" variant="secondary" disabled={busy} onClick={() => onDecide(p, "reject")}>
            Reject
          </Button>
        </div>
      )}
    </div>
  );
}

export default function AssistantPanel({ onApplied }: { onApplied: () => void }) {
  const { planBase, refresh } = usePlan();
  const url = `${planBase}/assistant`;
  const [open, setOpen] = useState(false);
  const [thread, setThread] = useState<AssistantThread | null>(null);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [deciding, setDeciding] = useState(false);
  const [error, setError] = useState("");
  const end = useRef<HTMLDivElement | null>(null);

  const load = useCallback(async () => {
    try {
      setThread(await get<AssistantThread>(url));
      setError("");
    } catch (e) {
      setError(friendly(e));
    }
  }, [url]);

  useEffect(() => {
    if (open) void load();
  }, [open, load]);

  // Poll while the assistant works.
  useEffect(() => {
    if (!open || thread?.status !== "running") return;
    const t = setTimeout(() => void load(), 1500);
    return () => clearTimeout(t);
  }, [open, thread, load]);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [thread?.messages.length, thread?.status]);

  async function send(message: string) {
    const m = message.trim();
    if (!m) return;
    setSending(true);
    try {
      setThread(await post<AssistantThread>(`${url}/messages`, { text: m }));
      setText("");
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setSending(false);
    }
  }

  async function decide(p: AssistantProposal, action: "apply" | "reject") {
    setDeciding(true);
    try {
      const r = await post<AssistantProposal>(`${url}/proposals/${p.id}/${action}`);
      if (r.status === "applied") {
        toast.success(`Proposal ${p.number} applied.`);
        await refresh();
        onApplied();
      } else if (r.status === "failed") toast.error(`Proposal ${p.number} failed: ${r.error}`);
      await load();
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setDeciding(false);
    }
  }

  async function reset() {
    try {
      await del(url);
      await load();
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  const running = thread?.status === "running";

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="fixed bottom-5 right-5 z-30 inline-flex items-center gap-2 rounded-full bg-brand-600 px-4 py-3 text-sm font-medium text-white shadow-lg hover:bg-brand-700"
      >
        <Sparkles className="h-4 w-4" aria-hidden /> Ask the assistant
      </button>
    );
  }

  return (
    <aside
      aria-label="Plan assistant"
      className="fixed inset-y-0 right-0 z-40 flex w-full max-w-md flex-col border-l border-slate-200 bg-slate-50 shadow-2xl"
    >
      <div className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3">
        <div>
          <p className="flex items-center gap-1.5 text-sm font-semibold">
            <Sparkles className="h-4 w-4 text-brand-600" aria-hidden /> Plan assistant
          </p>
          <p className="text-xs text-slate-500">
            {thread?.model_note ?? "AI draft. A team member reviews every number and citation."}
          </p>
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => void reset()}
            disabled={running}
            className="rounded p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600 disabled:opacity-40"
            title="New chat"
            aria-label="New chat"
          >
            <RotateCcw className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => setOpen(false)}
            className="rounded p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
            aria-label="Close"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      </div>

      <div className="flex-1 space-y-3 overflow-y-auto px-4 py-4 text-sm">
        {error && <Alert tone="bad">{error}</Alert>}
        {thread && !thread.configured && (
          <Alert tone="warn" title="Not set up yet">
            Add ANTHROPIC_API_KEY to the API service in Render to turn the assistant on.
          </Alert>
        )}
        {thread?.configured && thread.messages.length === 0 && (
          <div className="space-y-3">
            <p className="text-slate-600">
              Ask about this plan, or ask for changes. Changes show up here as proposals, and
              nothing changes until you click Apply.
            </p>
            <div className="space-y-2">
              {STARTERS.map((s) => (
                <button
                  key={s}
                  type="button"
                  disabled={running || sending}
                  onClick={() => void send(s)}
                  className="flex w-full items-start gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-left text-slate-700 hover:border-brand-300 hover:bg-brand-50"
                >
                  <MessageSquare className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" aria-hidden />
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}
        {thread?.messages.map((m: AssistantItem, i) =>
          m.type === "proposal" ? (
            <ProposalCard
              key={m.id}
              p={m}
              canEdit={thread.can_edit}
              busy={deciding || running}
              onDecide={(p, a) => void decide(p, a)}
            />
          ) : (
            <div key={i} className={cx("flex", m.role === "user" ? "justify-end" : "justify-start")}>
              <div
                className={cx(
                  "max-w-[90%] rounded-lg px-3 py-2",
                  m.role === "user"
                    ? "bg-brand-600 text-white"
                    : "border border-slate-200 bg-white text-slate-800",
                )}
              >
                {m.role === "user" ? <p className="whitespace-pre-wrap">{m.text}</p> : <Rich text={m.text} />}
              </div>
            </div>
          ),
        )}
        {running && (
          <p className="flex items-center gap-2 text-xs text-slate-500" role="status">
            <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden /> {thread?.activity || "Thinking"}
          </p>
        )}
        {thread?.status === "error" && thread.error && <Alert tone="bad">{thread.error}</Alert>}
        <div ref={end} />
      </div>

      <form
        className="border-t border-slate-200 bg-white p-3"
        onSubmit={(e) => {
          e.preventDefault();
          void send(text);
        }}
      >
        <div className="flex items-end gap-2">
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void send(text);
              }
            }}
            rows={2}
            maxLength={8000}
            placeholder={thread?.configured === false ? "Not set up yet" : "Ask about this plan"}
            disabled={!thread?.configured || running}
            className="min-h-[44px] flex-1 resize-none rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none focus:ring-1 focus:ring-brand-500 disabled:bg-slate-50"
            aria-label="Message"
          />
          <Button
            type="submit"
            icon={<Send className="h-4 w-4" aria-hidden />}
            loading={sending}
            disabled={!thread?.configured || running || !text.trim()}
            aria-label="Send"
          />
        </div>
        <p className="mt-1.5 text-[11px] text-slate-400">
          Client data is sent to Anthropic to answer. Never paste SSNs or EINs.
        </p>
      </form>
    </aside>
  );
}
