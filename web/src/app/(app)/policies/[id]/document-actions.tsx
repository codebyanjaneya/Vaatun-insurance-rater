"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { Loader2, ShieldCheck, Trash2 } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ApiError, api } from "@/lib/api/client";
import type { Me } from "@/lib/api/types";
import { STATEMENT_LABELS } from "@/lib/consent";

/**
 * Two owner-only document actions that the API already supports:
 *  - accept the CURRENT processing terms for this document (required before a document uploaded under older terms can
 *    be retried or reprocessed; nothing earlier is changed, the acceptance is a new record), and
 *  - delete the document (its PDF, analyses and jobs) after an explicit confirmation.
 */
export function DocumentActions({ id, me, consentRequired, onAccepted }: {
  id: string;
  me: Me | null;
  consentRequired: boolean;
  onAccepted: () => void;
}) {
  const router = useRouter();
  const [agreed, setAgreed] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const consent = me?.consent;
  const allAgreed = !!consent && consent.statements.every((s) => agreed[s]);

  async function accept() {
    if (!consent) return;
    setBusy(true);
    setError(null);
    try {
      await api.acceptDocumentConsent(id, {
        consent_version: consent.version,
        synthetic_or_deidentified: !!agreed.synthetic_or_deidentified,
        authorised_to_upload: !!agreed.authorised_to_upload,
        storage_and_processing_understood: !!agreed.storage_and_processing_understood,
      });
      setAgreed({});
      onAccepted();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "The terms could not be saved. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    setError(null);
    try {
      await api.deleteDocument(id);
      router.push("/history");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "The document could not be deleted. Please try again.");
      setBusy(false);
    }
  }

  return (
    <div className="grid gap-3 empty:hidden">
      {consentRequired && consent && (
        <Alert>
          <ShieldCheck aria-hidden />
          <AlertTitle>The processing terms have changed</AlertTitle>
          <AlertDescription>
            <p>{consent.text}</p>
            <fieldset className="mt-2 grid gap-2">
              <legend className="sr-only">Statements to accept</legend>
              {consent.statements.map((s) => (
                <label key={s} className="flex items-start gap-2 text-sm">
                  <input type="checkbox" className="mt-0.5 size-4" checked={!!agreed[s]} disabled={busy}
                    onChange={(e) => setAgreed({ ...agreed, [s]: e.target.checked })} />
                  <span>{STATEMENT_LABELS[s] ?? s}</span>
                </label>
              ))}
            </fieldset>
            <p className="mt-2 text-xs text-muted-foreground">
              Terms version {consent.version}. Accepting adds a new record for this document; earlier versions and
              analyses are kept.
            </p>
            <div className="mt-2">
              <Button size="sm" onClick={accept} disabled={busy || !allAgreed}>
                {busy ? <Loader2 className="animate-spin" aria-hidden /> : <ShieldCheck aria-hidden />}
                Accept updated terms
              </Button>
            </div>
          </AlertDescription>
        </Alert>
      )}
      {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
      {!confirmDelete ? (
        <div>
          <Button variant="ghost" size="sm" className="text-muted-foreground" onClick={() => setConfirmDelete(true)}>
            <Trash2 aria-hidden /> Delete document
          </Button>
        </div>
      ) : (
        <div role="group" aria-labelledby="delete-q" className="grid gap-2 rounded-md border bg-card p-3 text-sm"
          onKeyDown={(e) => {
            if (e.key === "Escape" && !busy) {
              e.stopPropagation();
              setConfirmDelete(false);
            }
          }}>
          <p id="delete-q">
            Delete this document, its stored PDF and all of its analyses and history? This cannot be undone.
          </p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="destructive" onClick={remove} disabled={busy} autoFocus>
              {busy ? <Loader2 className="animate-spin" aria-hidden /> : <Trash2 aria-hidden />}
              Delete permanently
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setConfirmDelete(false)} disabled={busy}>
              Cancel
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
