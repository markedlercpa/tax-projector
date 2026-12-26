"use client";

import { CheckCircle2, MessageSquare } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Badge, Button, cx } from "@/components/ui";
import { patch, post } from "@/lib/api";
import { dateTime, friendly } from "@/lib/format";
import type { PortalComment } from "@/lib/portal";

/** Comments on one section. `postPath` takes { section, body }; `resolvePath` (firm side only)
 * takes a comment id and returns the PATCH path. */
export default function CommentThread({
  section,
  comments,
  postPath,
  onAdded,
  resolvePath,
  placeholder = "Add a comment or answer for the Edler Zain team",
  compact = false,
}: {
  section: string;
  comments: PortalComment[];
  postPath: string;
  onAdded: (c: PortalComment) => void;
  resolvePath?: (id: string) => string;
  placeholder?: string;
  compact?: boolean;
}) {
  const mine = comments.filter((c) => c.section === section);
  const [open, setOpen] = useState(!compact || mine.length > 0);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);

  async function send() {
    if (!text.trim()) return;
    setBusy(true);
    try {
      const c = await post<PortalComment>(postPath, { section, body: text });
      onAdded(c);
      setText("");
    } catch (e) {
      toast.error(friendly(e));
    } finally {
      setBusy(false);
    }
  }

  async function resolve(c: PortalComment) {
    if (!resolvePath) return;
    try {
      const r = await patch<PortalComment>(resolvePath(c.id), {
        resolved: !c.resolved,
      });
      onAdded(r);
    } catch (e) {
      toast.error(friendly(e));
    }
  }

  if (!open)
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-brand-700 hover:text-brand-800"
      >
        <MessageSquare className="h-3.5 w-3.5" aria-hidden />
        Comment
      </button>
    );

  return (
    <div className="mt-3 space-y-2">
      {mine.map((c) => (
        <div
          key={c.id}
          className={cx(
            "rounded-md border px-3 py-2 text-sm",
            c.author_kind === "firm"
              ? "border-brand-100 bg-brand-50/60"
              : "border-slate-200 bg-white",
          )}
        >
          <div className="mb-1 flex items-center gap-2 text-xs text-slate-500">
            <span className="font-medium text-slate-700">{c.author}</span>
            {c.author_kind === "firm" && <Badge tone="brand">Edler Zain</Badge>}
            <span>{dateTime(c.created_at)}</span>
            {c.resolved && (
              <Badge tone="good">
                <CheckCircle2 className="mr-1 inline h-3 w-3" aria-hidden />
                Resolved
              </Badge>
            )}
            {resolvePath && c.author_kind === "client" && (
              <button
                type="button"
                className="ml-auto text-xs font-medium text-slate-600 hover:text-slate-900"
                onClick={() => resolve(c)}
              >
                {c.resolved ? "Reopen" : "Mark resolved"}
              </button>
            )}
          </div>
          <p className="whitespace-pre-wrap text-slate-800">{c.body}</p>
        </div>
      ))}
      <div className="flex gap-2">
        <label className="sr-only" htmlFor={`c-${section}`}>
          Comment
        </label>
        <textarea
          id={`c-${section}`}
          rows={2}
          maxLength={5000}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={placeholder}
          className="min-h-[2.5rem] flex-1 rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none focus:ring-1 focus:ring-brand-500"
        />
        <Button
          size="sm"
          className="self-end"
          loading={busy}
          disabled={!text.trim()}
          onClick={send}
        >
          Send
        </Button>
      </div>
    </div>
  );
}
