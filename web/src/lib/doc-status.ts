// Pure status rules shared by history, dashboard and the policy page (tested with `npm test`, no React).
import type { JobStatus } from "./api/types";

type JobLike = { status: JobStatus; kind?: "extract" | "reprocess" } | null | undefined;
type AnalysisLike = { is_final: boolean } | null | undefined;
type Tone = "neutral" | "info" | "warning" | "success" | "danger";

/** A failed or incomplete REPROCESS run leaves the earlier completed analysis current: the document counts as
 * completed (not as failed) in filters and totals. */
export function effectiveStatus(job: JobLike, analysis: AnalysisLike): JobStatus | null {
  if (!job) return null;
  if (job.kind === "reprocess" && (job.status === "failed" || job.status === "partial") && analysis?.is_final) {
    return "completed";
  }
  return job.status;
}

/** The status pill: says when a reprocess attempt failed while an analysis is still available. */
export function statusBadge(job: JobLike, analysis: AnalysisLike, base: Record<JobStatus, { label: string; tone: Tone }>) {
  if (!job) return null;
  if (job.kind === "reprocess" && analysis?.is_final) {
    if (job.status === "failed" || job.status === "partial") {
      return { label: "Completed · reprocess failed", tone: "warning" as Tone };
    }
    if (job.status === "queued" || job.status === "processing" || job.status === "quota_blocked") {
      return { label: `Completed · reprocessing (${base[job.status].label.toLowerCase()})`, tone: "info" as Tone };
    }
  }
  return base[job.status];
}

/** Whether Reprocess can do anything useful here, mirroring the server rules (the server still decides). */
export function reprocessAvailability(
  doc: { is_sample: boolean },
  me: { extraction_mode: "mock" | "replay" | "live"; external_processing: boolean } | null,
): { allowed: boolean; reason?: string } {
  if (!me) return { allowed: false, reason: "Checking whether reprocessing is available…" };
  if (me.extraction_mode === "mock") {
    return { allowed: false, reason: "Reprocessing is unavailable in local mock mode: the mock provider extracts no facts." };
  }
  if (!doc.is_sample && !me.external_processing) {
    return {
      allowed: false,
      reason: "Reprocessing is unavailable: external processing of uploaded policies is not authorised for this account.",
    };
  }
  if (me.extraction_mode === "replay") {
    return {
      allowed: true,
      reason: "Local replay mode: only saved results of earlier real runs can be replayed; without one the run fails and nothing is sent.",
    };
  }
  return { allowed: true };
}
