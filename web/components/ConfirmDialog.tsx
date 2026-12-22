"use client";

import { useEffect, useState } from "react";
import { Alert, Button, Field, Input, Modal } from "@/components/ui";
import { friendly } from "@/lib/format";

export type ConfirmRequest = {
  title: string;
  /** What will be removed, in plain words. */
  body: React.ReactNode;
  /** When set, the user must type this text to enable the button (for large deletes). */
  typeToConfirm?: string;
  confirmLabel?: string;
  run: () => Promise<unknown>;
};

/** One confirmation dialog for every delete. Errors stay in the dialog so the user can act. */
export default function ConfirmDialog({
  request,
  onClose,
}: {
  request: ConfirmRequest | null;
  onClose: () => void;
}) {
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    setTyped("");
    setError("");
    setBusy(false);
  }, [request]);

  const needs = request?.typeToConfirm;
  const ready = !needs || typed.trim() === needs;

  return (
    <Modal
      open={request !== null}
      onOpenChange={(o) => !o && !busy && onClose()}
      title={request?.title ?? ""}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button
            variant="danger"
            loading={busy}
            disabled={!ready}
            onClick={async () => {
              if (!request) return;
              setBusy(true);
              setError("");
              try {
                await request.run();
                onClose();
              } catch (e) {
                setError(friendly(e));
                setBusy(false);
              }
            }}
          >
            {request?.confirmLabel ?? "Delete"}
          </Button>
        </>
      }
    >
      <div className="text-sm text-slate-700">{request?.body}</div>
      {needs && (
        <Field label={`Type "${needs}" to confirm`} htmlFor="confirm-text">
          <Input
            id="confirm-text"
            autoComplete="off"
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
          />
        </Field>
      )}
      {error && <Alert tone="bad">{error}</Alert>}
    </Modal>
  );
}
