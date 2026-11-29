"use client";

import Link from "next/link";
import { useParams, usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, ArrowLeft, Check, Clock, FileText, Info, Loader2, RefreshCw, ShieldAlert, X } from "lucide-react";

import { ErrorState, StatusPill } from "@/components/policy-ui";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, api } from "@/lib/api/client";
import type { AnalysisSummary, DocumentDetail, Job, Me, WorkerStatus } from "@/lib/api/types";
import { reprocessAvailability, statusBadge } from "@/lib/doc-status";
import { JOB_STATUS, RATING_STATUS, formatDateTime, insurerLabel, ratingView } from "@/lib/format";
import { errorText } from "@/lib/use-documents";

import { DocumentActions } from "./document-actions";
import { Workspace } from "./workspace";
import { cn } from "@/lib/utils";

const ACTIVE_POLL_MS = 3000; // queued / processing
const QUOTA_POLL_MS = 30000; // quota_blocked: the reset is minutes or hours away

// Worker stages (backend/worker): claimed -> ocr (pages) -> extract (tasks) -> done.
const STEPS = [
  { key: "queued", label: "Queued" },
  { key: "ocr", label: "Reading pages" },
  { key: "extract", label: "Extracting facts" },
  { key: "done", label: "Rating and saving" },
] as const;

const FAILURES: Record<string, { title: string; text: string; retry: boolean }> = {
  external_processing_not_authorized: {
    title: "Processing is not authorised for this upload",
    text: "Automatic extraction of uploaded (non-sample) policies is disabled for your account until an operator authorises external processing. The PDF is stored privately; nothing was sent to the extraction provider.",
    retry: false,
  },
  worker_lost: {
    title: "Processing was interrupted repeatedly",
    text: "The processing worker restarted several times while handling this policy. You can try again.",
    retry: true,
  },
  file_missing: { title: "The stored PDF could not be found", text: "Please upload the policy again.", retry: false },
  ocr_unavailable: {
    title: "Local text recognition is unavailable",
    text: "The worker could not run local OCR, so no page was sent anywhere. Please try again later.",
    retry: true,
  },
  extraction_failed: {
    title: "No facts could be extracted",
    text: "The extraction provider did not return usable results after several attempts.",
    retry: true,
  },
  replay_cache_miss: {
    title: "No saved extraction result for this document",
    text: "Local replay mode only replays saved results of earlier real extraction runs, and none exists for this document. Nothing was sent to the extraction provider.",
    retry: false,
  },
  internal_error: { title: "Processing failed", text: "An internal error stopped processing.", retry: true },
};

function stepIndex(job: Job): number {
  if (job.status === "completed" || job.status === "partial") return STEPS.length;
  const s = job.progress?.stage ?? job.stage;
  if (s === "extract") return 2;
  if (s === "ocr") return 1;
  if (job.status === "processing") return 1;
  return 0;
}

function timeAt(iso: string | null) {
  return iso ? new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }) : "";
}

function Steps({ job }: { job: Job }) {
  const current = stepIndex(job);
  const failed = job.status === "failed";
  return (
    <ol className="grid gap-0 sm:grid-cols-4" aria-label="Processing stages">
      {STEPS.map((step, i) => {
        const done = i < current;
        const active = i === current && !failed && job.status !== "completed";
        const p = job.progress;
        const detail =
          active && step.key === "ocr" && p?.total
            ? `Page ${Math.min((p.done ?? 0) + 1, p.total)} of ${p.total}`
            : active && step.key === "extract" && p?.total
              ? `Task ${Math.min((p.done ?? 0) + 1, p.total)} of ${p.total}`
              : null;
        return (
          <li key={step.key} className="flex items-center gap-3 border-b py-3 transition-colors duration-300 sm:flex-col sm:items-start sm:border-b-0 sm:border-t-2 sm:pt-3 sm:pr-4"
            style={{ borderTopColor: done || active ? "var(--primary)" : undefined }}>
            <span
              className={cn(
                "flex size-6 shrink-0 items-center justify-center rounded-full border text-xs transition-colors duration-300",
                done && "border-primary bg-primary text-primary-foreground",
                active && "border-primary text-primary",
              )}
            >
              {done ? <Check className="size-3.5" aria-hidden /> : active ? <Loader2 className="size-3.5 animate-spin" aria-hidden /> : i + 1}
            </span>
            <div>
              <p className={cn("text-sm", done || active ? "font-medium text-foreground" : "text-muted-foreground")}>{step.label}</p>
              {detail && <p className="text-xs text-muted-foreground tabular-nums">{detail}</p>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

const WORKER_POLL_MS = 15000;

/** Queue messaging from the worker's real heartbeat (never an invented estimate). Checked only while this page is
 * visible and the job is waiting or running. */
function WorkerNotice({ phase }: { phase: "queued" | "processing" }) {
  const [status, setStatus] = useState<WorkerStatus["status"] | null>(null);
  useEffect(() => {
    let live = true;
    let t: ReturnType<typeof setTimeout>;
    const tick = async () => {
      if (document.visibilityState === "visible") {
        try {
          const s = await api.workerStatus();
          if (live) setStatus(s.status);
        } catch {
          // keep the last known status
        }
      }
      if (live) t = setTimeout(tick, WORKER_POLL_MS);
    };
    void tick();
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, []);
  const offline = status === "unavailable" || status === "unknown";
  if (offline) {
    return (
      <Alert>
        <Clock aria-hidden />
        <AlertTitle>{phase === "queued" ? "Safely queued: processing is temporarily offline" : "Paused: processing is temporarily offline"}</AlertTitle>
        <AlertDescription>
          {phase === "queued"
            ? "Your PDF is stored securely and its processing job is saved. It starts automatically when the processing service is back online."
            : "The processing service stopped responding. The job resumes automatically from its last saved step when the service is back online; finished pages are not processed again."}{" "}
          No time estimate is available. You can close this page; the result will appear in your policy history.
        </AlertDescription>
      </Alert>
    );
  }
  if (phase === "queued") {
    return (
      <p className="text-sm text-muted-foreground">
        {status === "busy"
          ? "The processing service is finishing another document. This policy is queued and starts automatically next."
          : "Waiting for the processing service to pick this policy up."}
      </p>
    );
  }
  return <p className="text-sm text-muted-foreground">Processing. This page updates automatically.</p>;
}

function StatusMessage({ job, me }: { job: Job; me: Me | null }) {
  if (job.status === "queued") {
    if (job.provider_blocked_until) {
      return (
        <Alert>
          <Clock aria-hidden />
          <AlertTitle>Waiting for the extraction provider&apos;s quota</AlertTitle>
          <AlertDescription>
            The provider&apos;s daily quota is used up. This policy will start automatically after about{" "}
            {timeAt(job.provider_blocked_until)}.
          </AlertDescription>
        </Alert>
      );
    }
    if (job.attempts > 0 && job.next_attempt_at && new Date(job.next_attempt_at) > new Date()) {
      return (
        <Alert>
          <RefreshCw aria-hidden />
          <AlertTitle>Retrying after a temporary problem</AlertTitle>
          <AlertDescription>
            Attempt {job.attempts} of {job.max_attempts} did not finish
            {job.error_code ? ` (${job.error_code.replace(/^retry_/, "").replace(/_/g, " ")})` : ""}. The next attempt
            starts at about {timeAt(job.next_attempt_at)}; finished pages are kept.
          </AlertDescription>
        </Alert>
      );
    }
    return <WorkerNotice phase="queued" />;
  }
  if (job.status === "processing") {
    return <WorkerNotice phase="processing" />;
  }
  if (job.status === "quota_blocked") {
    return (
      <Alert>
        <Clock aria-hidden />
        <AlertTitle>Paused: extraction provider quota reached</AlertTitle>
        <AlertDescription>
          The free daily quota of the extraction provider is used up. Processing resumes automatically
          {job.resume_at ? ` at about ${formatDateTime(job.resume_at)}` : " when the quota resets"}. Pages already
          extracted are kept and will not be sent again.
        </AlertDescription>
      </Alert>
    );
  }
  if (job.status === "partial") {
    return (
      <Alert>
        <ShieldAlert aria-hidden />
        <AlertTitle>Extraction incomplete: commission rates withheld</AlertTitle>
        <AlertDescription>
          Some pages could not be extracted after several attempts. Because those pages could change or contradict the
          result, no commission rate is shown. You can retry; finished pages are reused.
        </AlertDescription>
      </Alert>
    );
  }
  if (job.status === "failed") {
    const f = FAILURES[job.error_code ?? ""] ?? {
      title: "Processing failed",
      text: job.error_message ?? "Processing stopped.",
      retry: true,
    };
    return (
      <Alert variant="destructive">
        <AlertCircle aria-hidden />
        <AlertTitle>{f.title}</AlertTitle>
        <AlertDescription>
          {f.text}
          {job.error_code === "external_processing_not_authorized" && me?.external_processing && (
            <> Your account has since been authorised, so you can retry now.</>
          )}
        </AlertDescription>
      </Alert>
    );
  }
  return null;
}

function Result({ analysis }: { analysis: AnalysisSummary | undefined }) {
  const v = ratingView(analysis ?? null);
  if (v.kind === "refusal") {
    return (
      <Alert>
        <Info aria-hidden />
        <AlertTitle>{v.label}</AlertTitle>
        <AlertDescription>The document was processed, but no commission rate applies to it.</AlertDescription>
      </Alert>
    );
  }
  if (v.kind !== "rated") return null;
  const s = RATING_STATUS[v.status];
  return (
    <div className="rounded-md border p-4">
      <div className="flex flex-wrap items-center gap-3">
        <StatusPill label={s.label} tone={s.tone} />
        {analysis?.insurer_id && <span className="text-sm text-muted-foreground">{insurerLabel(analysis.insurer_id)}</span>}
        {analysis?.confidence && <span className="text-xs text-muted-foreground">Confidence: {analysis.confidence}</span>}
      </div>
      <dl className="mt-4 grid grid-cols-2 gap-4 sm:max-w-sm">
        <div>
          <dt className="text-xs text-muted-foreground">Own damage (OD)</dt>
          <dd className="text-xl font-light tabular-nums">{v.od}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">Third party (TP)</dt>
          <dd className="text-xl font-light tabular-nums">{v.tp}</dd>
        </div>
      </dl>
      <p className="mt-4 text-xs text-muted-foreground">
        The full analysis with citations and the decision trace will be available in the analysis workspace.
      </p>
    </div>
  );
}

type State = { kind: "loading" } | { kind: "error"; error: ApiError } | { kind: "ready"; detail: DocumentDetail };

export function Processing() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const pathname = usePathname();
  const duplicate = useSearchParams().get("duplicate") === "1";
  const [state, setState] = useState<State>({ kind: "loading" });
  const [me, setMe] = useState<Me | null>(null);
  const [retrying, setRetrying] = useState(false);
  const [retryError, setRetryError] = useState<string | null>(null);
  const [confirmReprocess, setConfirmReprocess] = useState(false);
  const [consentRequired, setConsentRequired] = useState(false);
  const reprocessButton = useRef<HTMLButtonElement | null>(null);
  // Escape (or Cancel) closes the confirmation and returns focus to the button that opened it
  const closeConfirm = useCallback(() => {
    setConfirmReprocess(false);
    setTimeout(() => reprocessButton.current?.focus(), 0);
  }, []);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const load = useCallback(async () => {
    try {
      const detail = await api.getDocument(id);
      setState({ kind: "ready", detail });
    } catch (e) {
      setState({ kind: "error", error: e instanceof ApiError ? e : new ApiError(0, "unknown", String(e)) });
    }
  }, [id]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- initial data load (restores status after refresh)
    void load();
    api.me().then(setMe, () => setMe(null));
  }, [load]);

  // Poll the job while it is active; the whole document is refetched so analyses appear when the job finishes.
  const job = state.kind === "ready" ? state.detail.jobs[0] : undefined;
  useEffect(() => {
    if (!job) return;
    const delay =
      job.status === "queued" || job.status === "processing"
        ? ACTIVE_POLL_MS
        : job.status === "quota_blocked"
          ? QUOTA_POLL_MS
          : null;
    if (delay === null) return;
    const tick = async () => {
      if (document.visibilityState === "visible") {
        try {
          const fresh = await api.getJob(job.id);
          if (fresh.status !== job.status || fresh.stage !== job.stage || JSON.stringify(fresh.progress) !== JSON.stringify(job.progress)
              || fresh.next_attempt_at !== job.next_attempt_at || fresh.provider_blocked_until !== job.provider_blocked_until) {
            await load();
            return;
          }
        } catch {
          // transient polling error: keep the last known state and try again
        }
      }
      timer.current = setTimeout(tick, delay);
    };
    timer.current = setTimeout(tick, delay);
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [job, load]);

  // L1: the tab title says what the page shows (the static metadata cannot know it)
  useEffect(() => {
    if (state.kind !== "ready") return;
    // a reprocess run (active or failed) keeps showing the earlier analysis, so the page is still an analysis
    const finished = job && (job.status === "completed" || job.status === "partial" ||
      (job.kind === "reprocess" && state.detail.analyses.some((a) => a.is_final)));
    const title = `${state.detail.document.filename} · ${finished ? "Analysis" : "Processing"} · Vaatun Rater`;
    document.title = title;
    // a client navigation (e.g. dismissing the duplicate notice) re-applies the route's static metadata afterwards
    const again = setTimeout(() => {
      document.title = title;
    }, 400);
    return () => clearTimeout(again);
  }, [state, job, duplicate]);

  async function retry() {
    if (!job) return;
    setRetrying(true);
    setRetryError(null);
    try {
      await api.retryJob(job.id);
      await load();
    } catch (e) {
      if (e instanceof ApiError && e.code === "consent_outdated") {
        setConsentRequired(true);
        api.me().then(setMe, () => undefined);
      }
      setRetryError(e instanceof ApiError ? e.message : "The retry could not be started.");
    } finally {
      setRetrying(false);
    }
  }

  async function reprocess() {
    setRetrying(true);
    setRetryError(null);
    try {
      await api.reprocessDocument(id);
      setConfirmReprocess(false);
      await load();
    } catch (e) {
      if (e instanceof ApiError && e.code === "consent_outdated") {
        setConsentRequired(true);
        api.me().then(setMe, () => undefined);
      }
      setRetryError(e instanceof ApiError ? e.message : "Reprocessing could not be started.");
    } finally {
      setRetrying(false);
    }
  }

  if (state.kind === "loading") return <Skeleton className="h-80 max-w-4xl" />;
  if (state.kind === "error") {
    return (
      <div className="max-w-4xl rounded-md border bg-card">
        {state.error.status === 404 ? (
          <ErrorState message="This policy does not exist or belongs to another account." onRetry={load} />
        ) : (
          <ErrorState message={errorText(state.error)} onRetry={load} />
        )}
      </div>
    );
  }

  const { document: doc, analyses } = state.detail;
  // every final version of the document, oldest first (history is linear: extraction, clarifications, reprocess
  // runs); an incomplete analysis is listed only while it belongs to the latest job
  const versions: AnalysisSummary[] = [...analyses].reverse().filter((a) => a.is_final || a.job_id === job?.id);
  const latestAnalysis = versions[versions.length - 1];
  const reprocessing = job?.kind === "reprocess" && job.status !== "completed";
  const canReprocess = job?.status === "completed" && !!latestAnalysis?.is_final;
  const reprocessInfo = reprocessAvailability(doc, me);
  const status = statusBadge(job, latestAnalysis, JOB_STATUS);
  // the backend accepts retries for failed/partial jobs; offer it only where a retry can actually help
  const failure = job ? FAILURES[job.error_code ?? ""] : undefined;
  const authorisedNow = job?.error_code === "external_processing_not_authorized" && !!me?.external_processing;
  const canRetry =
    !!job && (job.status === "partial" || (job.status === "failed" && (!failure || failure.retry || authorisedNow)));

  const header = (
    <>
      <Link href="/history" className="inline-flex w-fit items-center gap-1 text-sm text-primary hover:underline">
        <ArrowLeft className="size-3.5" aria-hidden /> Policy history
      </Link>
      <div className="flex flex-wrap items-start gap-4">
        <FileText className="mt-1 size-6 text-primary" aria-hidden />
        <div className="min-w-0 flex-1">
          <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
            <h1 className="min-w-0 text-2xl font-semibold tracking-tight [overflow-wrap:anywhere]">{doc.filename}</h1>
            {status && <StatusPill {...status} />}
          </div>
          <p className="mt-1 text-sm text-muted-foreground">
            {doc.page_count} {doc.page_count === 1 ? "page" : "pages"} · {(doc.size_bytes / 1048576).toFixed(1)} MB ·
            uploaded {formatDateTime(doc.created_at)}
            {doc.is_sample ? " · challenge sample policy" : ""}
          </p>
        </div>
      </div>
      <DocumentActions id={id} me={me} consentRequired={consentRequired} onAccepted={() => {
        setConsentRequired(false);
        setRetryError(null);
      }} />
      {duplicate && (
        <Alert>
          <Info aria-hidden />
          <AlertTitle>Already uploaded</AlertTitle>
          <AlertDescription>You uploaded this exact PDF before, so the existing record is shown instead of a copy.</AlertDescription>
          <button type="button" onClick={() => router.replace(pathname)} aria-label="Dismiss notice"
            className="absolute top-2 right-2 rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground">
            <X className="size-4" aria-hidden />
          </button>
        </Alert>
      )}
    </>
  );

  // finished job with a stored analysis -> split workspace (status + retry stay on top of the analysis panel)
  // (a reprocess run keeps the completed analysis on screen while it runs, and after it fails)
  if (job && (job.status === "completed" || job.status === "partial" || reprocessing) && latestAnalysis) {
    const compactStatus = (
      <div className="grid gap-3 empty:hidden">
        {(job.status === "partial" || reprocessing) && (
          <div aria-live="polite" className="grid gap-2">
            <StatusMessage job={job} me={me} />
            {reprocessing && (
              <p className="text-sm text-muted-foreground">
                Reprocessing: the analysis below stays the current version unless the new run completes.
              </p>
            )}
          </div>
        )}
        {retryError && <p className="text-sm text-destructive" role="alert">{retryError}</p>}
        {canRetry && (
          <div>
            <Button onClick={retry} disabled={retrying}>
              {retrying ? <Loader2 className="animate-spin" aria-hidden /> : <RefreshCw aria-hidden />}
              Retry processing
            </Button>
          </div>
        )}
        {canReprocess && !confirmReprocess && (
          <div className="grid gap-1.5">
            <div>
              <Button ref={reprocessButton} variant="outline" size="sm" onClick={() => setConfirmReprocess(true)}
                disabled={!reprocessInfo.allowed} aria-describedby={reprocessInfo.reason ? "reprocess-note" : undefined}>
                <RefreshCw aria-hidden /> Reprocess document
              </Button>
            </div>
            {reprocessInfo.reason && <p id="reprocess-note" className="text-xs text-muted-foreground">{reprocessInfo.reason}</p>}
          </div>
        )}
        {canReprocess && confirmReprocess && (
          <div role="group" aria-labelledby="reprocess-q" className="grid gap-2 rounded-md border bg-card p-3 text-sm"
            onKeyDown={(e) => {
              if (e.key === "Escape" && !retrying) {
                e.stopPropagation();
                closeConfirm();
              }
            }}>
            <p id="reprocess-q">
              Run extraction again on the stored PDF with the current pipeline? Earlier versions and your answers are
              kept; a new version is added only if the run completes. Your answers are not reused as policy facts.
            </p>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" onClick={reprocess} disabled={retrying} autoFocus>
                {retrying ? <Loader2 className="animate-spin" aria-hidden /> : <RefreshCw aria-hidden />}
                Confirm reprocess
              </Button>
              <Button size="sm" variant="ghost" onClick={closeConfirm} disabled={retrying}>
                Cancel
              </Button>
            </div>
          </div>
        )}
      </div>
    );
    return (
      <div className="grid gap-5 lg:flex lg:h-[calc(100svh-3rem)] lg:flex-col lg:gap-4">
        <div className="grid gap-3 lg:shrink-0">{header}</div>
        <div className="lg:min-h-0 lg:flex-1">
          <Workspace document={doc} versions={versions} status={compactStatus} onClarified={load} />
        </div>
      </div>
    );
  }

  return (
    <div className="grid max-w-4xl gap-6">
      <Link href="/history" className="inline-flex w-fit items-center gap-1 text-sm text-primary hover:underline">
        <ArrowLeft className="size-3.5" aria-hidden /> Policy history
      </Link>

      <div className="flex flex-wrap items-start gap-4">
        <FileText className="mt-1 size-6 text-primary" aria-hidden />
        <div className="min-w-0 flex-1">
          <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
            <h1 className="min-w-0 text-2xl font-semibold tracking-tight [overflow-wrap:anywhere]">{doc.filename}</h1>
            {status && <StatusPill {...status} />}
          </div>
          <p className="mt-1 text-sm text-muted-foreground">
            {doc.page_count} {doc.page_count === 1 ? "page" : "pages"} · {(doc.size_bytes / 1048576).toFixed(1)} MB ·
            uploaded {formatDateTime(doc.created_at)}
            {doc.is_sample ? " · challenge sample policy" : ""}
          </p>
        </div>
      </div>

      {duplicate && (
        <Alert>
          <Info aria-hidden />
          <AlertTitle>Already uploaded</AlertTitle>
          <AlertDescription>You uploaded this exact PDF before, so the existing record is shown instead of a copy.</AlertDescription>
        </Alert>
      )}

      <section className="grid gap-5 rounded-md border bg-card p-5">
        <h2 className="text-[15px] font-medium">Processing</h2>
        {job ? (
          <>
            <Steps job={job} />
            <div aria-live="polite">
              <StatusMessage job={job} me={me} />
            </div>
            {job.status === "completed" && <Result analysis={latestAnalysis} />}
            {retryError && <p className="text-sm text-destructive" role="alert">{retryError}</p>}
            {canRetry && (
              <div>
                <Button onClick={retry} disabled={retrying}>
                  {retrying ? <Loader2 className="animate-spin" aria-hidden /> : <RefreshCw aria-hidden />}
                  Retry processing
                </Button>
              </div>
            )}
          </>
        ) : (
          <p className="text-sm text-muted-foreground">No processing job exists for this document.</p>
        )}
      </section>
    </div>
  );
}
