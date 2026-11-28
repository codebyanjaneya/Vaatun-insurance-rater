"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState, type DragEvent } from "react";
import { AlertCircle, FileText, Info, Loader2, RefreshCw, UploadCloud, X } from "lucide-react";

import { ErrorState } from "@/components/policy-ui";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, api, uploadWithProgress, type UploadHandle } from "@/lib/api/client";
import type { Me } from "@/lib/api/types";
import { errorText } from "@/lib/use-documents";
import { cn } from "@/lib/utils";

// Wording for the backend's consent statement keys (backend/app/config.py CONSENT_STATEMENTS).
const STATEMENT_LABELS: Record<string, string> = {
  synthetic_or_deidentified: "This PDF is a synthetic or de-identified motor policy.",
  authorised_to_upload: "I am authorised to upload this document.",
  storage_and_processing_understood: "I have read and understand how the document is stored and processed (above).",
};

// Messages for the backend's upload error codes (backend/app/api.py).
const UPLOAD_ERRORS: Record<string, string> = {
  not_a_pdf: "This file is not a PDF.",
  invalid_pdf: "The PDF could not be opened. It may be damaged.",
  encrypted_pdf: "Password-protected PDFs are not supported. Remove the password and try again.",
  page_count: "The PDF has too many pages.",
  too_large: "The PDF is larger than the upload limit.",
  consent_required: "Please confirm all statements before uploading.",
  consent_outdated: "The upload terms have changed. Please review them again.",
  upload_limit: "You have reached the daily upload limit. Please try again tomorrow.",
  storage_unavailable: "File storage is temporarily unavailable. Please try again shortly.",
  not_invited: "Your account has not been approved for uploads.",
};

function formatSize(bytes: number) {
  return bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

/** Checks the browser can make before sending (the server re-checks everything, including the page count). */
async function validate(file: File, maxBytes: number): Promise<string | null> {
  if (!/\.pdf$/i.test(file.name) && file.type !== "application/pdf") return "Only PDF files can be uploaded.";
  if (file.size === 0) return "The file is empty.";
  if (file.size > maxBytes) return `The PDF is ${formatSize(file.size)}; the limit is ${formatSize(maxBytes)}.`;
  const head = new TextDecoder().decode(await file.slice(0, 5).arrayBuffer());
  if (head !== "%PDF-") return "This file does not look like a PDF.";
  return null;
}

type MeState = { kind: "loading" } | { kind: "error"; error: ApiError } | { kind: "ready"; me: Me };

export function UploadForm() {
  const router = useRouter();
  const input = useRef<HTMLInputElement>(null);
  const upload = useRef<UploadHandle | null>(null);
  const [meState, setMeState] = useState<MeState>({ kind: "loading" });
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [agreed, setAgreed] = useState<Record<string, boolean>>({});
  const [progress, setProgress] = useState<{ sent: number; total: number } | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const loadMe = useCallback(() => {
    setMeState({ kind: "loading" });
    api.me().then(
      (me) => setMeState({ kind: "ready", me }),
      (e) => setMeState({ kind: "error", error: e instanceof ApiError ? e : new ApiError(0, "unknown", String(e)) }),
    );
  }, []);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- initial data load
    loadMe();
    return () => upload.current?.abort();
  }, [loadMe]);

  if (meState.kind === "loading") return <Skeleton className="h-96" />;
  if (meState.kind === "error") {
    return (
      <div className="rounded-md border bg-card">
        <ErrorState message={errorText(meState.error)} onRetry={loadMe} />
      </div>
    );
  }
  const { me } = meState;
  const uploading = progress !== null;
  const allAgreed = me.consent.statements.every((s) => agreed[s]);

  async function choose(f: File | undefined) {
    if (!f) return;
    setSubmitError(null);
    const err = await validate(f, me.limits.max_upload_bytes);
    setFile(err ? null : f);
    setFileError(err);
  }

  function onDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setDragging(false);
    if (!uploading) void choose(e.dataTransfer.files?.[0]);
  }

  async function submit() {
    if (!file || !allAgreed) return;
    setSubmitError(null);
    setProgress({ sent: 0, total: file.size });
    upload.current = uploadWithProgress(
      file,
      {
        consent_version: me.consent.version,
        synthetic_or_deidentified: !!agreed.synthetic_or_deidentified,
        authorised_to_upload: !!agreed.authorised_to_upload,
        storage_and_processing_understood: !!agreed.storage_and_processing_understood,
      },
      (sent, total) => setProgress({ sent, total }),
    );
    try {
      const res = await upload.current.promise;
      router.push(`/policies/${res.document.id}${res.duplicate ? "?duplicate=1" : ""}`);
    } catch (e) {
      setProgress(null);
      const err = e instanceof ApiError ? e : new ApiError(0, "unknown", String(e));
      if (err.code === "aborted") return;
      if (err.code === "consent_outdated") loadMe();
      setSubmitError(UPLOAD_ERRORS[err.code] ?? (err.status ? `${err.message}` : errorText(err)));
    } finally {
      upload.current = null;
    }
  }

  const pct = progress && progress.total ? Math.round((progress.sent / progress.total) * 100) : 0;

  return (
    <div className="grid gap-6">
      {me.extraction_mode === "mock" && (
        <Alert>
          <Info aria-hidden />
          <AlertTitle>Local test mode: mock extraction</AlertTitle>
          <AlertDescription>
            Uploads are processed by a local mock provider: no AI extraction is performed and nothing is sent to any
            external service. Results contain no facts from the PDF and are test data; you can supply facts through
            clarification questions. The terms below describe live extraction.
          </AlertDescription>
        </Alert>
      )}
      {me.extraction_mode === "replay" && (
        <Alert>
          <Info aria-hidden />
          <AlertTitle>Local replay mode: saved real extraction results</AlertTitle>
          <AlertDescription>
            Processing replays saved results of earlier real AI extraction runs; no new extraction requests are made.
            Only documents with saved results (the challenge&apos;s sample policies) can complete; any other PDF stops
            with a clear failure and nothing is sent to the extraction provider.
          </AlertDescription>
        </Alert>
      )}
      {me.extraction_mode === "live" && !me.external_processing && (
        <Alert>
          <Info aria-hidden />
          <AlertTitle>Automatic extraction is not enabled for your uploads</AlertTitle>
          <AlertDescription>
            Your PDF will be stored privately and listed in your history. Extraction of uploaded policies (other than the
            challenge&apos;s sample policies) needs operator authorisation for your account; until then processing stops
            with a clear &ldquo;not authorised&rdquo; status and nothing is sent to the extraction provider.
          </AlertDescription>
        </Alert>
      )}

      <section className="rounded-md border bg-card p-5">
        <h2 className="text-[15px] font-medium">Policy document</h2>
        <p className="mt-1 text-xs text-muted-foreground">
          PDF only · up to {formatSize(me.limits.max_upload_bytes)} and {me.limits.max_pages} pages ·{" "}
          {me.limits.max_uploads_per_day} new uploads per day
        </p>

        <input
          ref={input}
          type="file"
          accept="application/pdf,.pdf"
          className="sr-only"
          tabIndex={-1}
          onChange={(e) => {
            void choose(e.target.files?.[0]);
            e.target.value = "";
          }}
        />

        {!file ? (
          <div
            role="button"
            tabIndex={0}
            aria-label="Choose a PDF to upload, or drop it here"
            onClick={() => input.current?.click()}
            onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), input.current?.click())}
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
            className={cn(
              "mt-4 flex cursor-pointer flex-col items-center gap-2 rounded-md border border-dashed px-6 py-12 text-center transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
              dragging ? "border-primary bg-accent" : "hover:border-primary/50 hover:bg-muted/40",
            )}
          >
            <UploadCloud className="size-8 text-primary" aria-hidden />
            <p className="text-sm font-medium">Drag and drop a policy PDF here</p>
            <p className="text-xs text-muted-foreground">
              or <span className="text-primary underline-offset-2 hover:underline">browse your files</span>
            </p>
          </div>
        ) : (
          <div className="mt-4 flex items-center gap-3 rounded-md border px-4 py-3">
            <FileText className="size-5 shrink-0 text-primary" aria-hidden />
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-medium">{file.name}</p>
              <p className="text-xs text-muted-foreground">{formatSize(file.size)}</p>
            </div>
            {!uploading && (
              <>
                <Button variant="outline" size="sm" onClick={() => input.current?.click()}>
                  <RefreshCw aria-hidden />
                  Replace
                </Button>
                <Button variant="ghost" size="sm" onClick={() => setFile(null)} aria-label="Remove file">
                  <X aria-hidden />
                  Remove
                </Button>
              </>
            )}
          </div>
        )}
        {fileError && (
          <p className="mt-3 flex items-center gap-2 text-sm text-destructive" role="alert">
            <AlertCircle className="size-4" aria-hidden />
            {fileError}
          </p>
        )}
      </section>

      <section className="rounded-md border bg-card p-5">
        <h2 className="text-[15px] font-medium">Privacy and authorisation</h2>
        <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{me.consent.text}</p>
        <fieldset className="mt-4 grid gap-3" disabled={uploading}>
          <legend className="sr-only">Upload statements</legend>
          {me.consent.statements.map((s) => (
            <label key={s} className="flex cursor-pointer items-start gap-3 text-sm">
              <input
                type="checkbox"
                className="mt-0.5 size-4 shrink-0 accent-[var(--primary)]"
                checked={!!agreed[s]}
                onChange={(e) => setAgreed((a) => ({ ...a, [s]: e.target.checked }))}
              />
              <span>{STATEMENT_LABELS[s] ?? s}</span>
            </label>
          ))}
        </fieldset>
        <p className="mt-3 text-xs text-muted-foreground">Terms version {me.consent.version}</p>
      </section>

      {submitError && (
        <Alert variant="destructive" role="alert">
          <AlertCircle aria-hidden />
          <AlertTitle>Upload failed</AlertTitle>
          <AlertDescription>{submitError}</AlertDescription>
        </Alert>
      )}

      {uploading && (
        <div className="grid gap-2" aria-live="polite">
          <div className="flex justify-between text-xs text-muted-foreground">
            <span>{pct < 100 ? "Uploading…" : "Upload received, checking the PDF…"}</span>
            <span className="tabular-nums">
              {formatSize(progress.sent)} of {formatSize(progress.total)}
            </span>
          </div>
          <div className="h-1.5 rounded-full bg-muted" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
            <div className="h-full rounded-full bg-primary transition-[width]" style={{ width: `${pct}%` }} />
          </div>
        </div>
      )}

      <div className="flex items-center justify-end gap-3">
        {uploading && (
          <Button variant="ghost" onClick={() => upload.current?.abort()}>
            Cancel
          </Button>
        )}
        <Button onClick={submit} disabled={!file || !allAgreed || uploading}>
          {uploading ? <Loader2 className="animate-spin" aria-hidden /> : <UploadCloud aria-hidden />}
          {uploading ? "Uploading…" : "Upload and analyse"}
        </Button>
      </div>
    </div>
  );
}
