import type { AnalysisSummary, Applicability, ComponentSummary, JobStatus, RatingStatus } from "@/lib/api/types";

// Insurer ids produced by the rating engine (rater/normalize.py INSURER_ALIASES); unknown ones are "other:<slug>".
const INSURERS: Record<string, string> = {
  hdfc_ergo: "HDFC ERGO",
  go_digit: "Go Digit",
  reliance: "Reliance General",
  tata_aig: "Tata AIG",
};

export function insurerLabel(id: string | null | undefined): string | null {
  if (!id) return null;
  if (INSURERS[id]) return INSURERS[id];
  const slug = id.startsWith("other:") ? id.slice(6) : id;
  return slug.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export const JOB_STATUS: Record<JobStatus, { label: string; tone: Tone }> = {
  queued: { label: "Queued", tone: "neutral" },
  processing: { label: "Processing", tone: "info" },
  quota_blocked: { label: "Waiting for quota", tone: "warning" },
  completed: { label: "Completed", tone: "success" },
  partial: { label: "Incomplete", tone: "warning" },
  failed: { label: "Failed", tone: "danger" },
};

export const RATING_STATUS: Record<RatingStatus, { label: string; tone: Tone }> = {
  resolved: { label: "Resolved", tone: "success" },
  ambiguous: { label: "Ambiguous", tone: "warning" },
  unsupported: { label: "Unsupported", tone: "neutral" },
};

export type Tone = "neutral" | "info" | "success" | "warning" | "danger";

export const APPLICABILITY: Record<Applicability, string> = {
  applicable: "",
  not_applicable: "Not applicable",
  not_payable: "Not payable",
  not_published: "Not published",
  undetermined: "Undetermined",
};

/** "15%" when a rate applies; otherwise a label, never "0%". An unsupported rating means the grids do not cover the
 * policy: its open components read "Not covered", not "Undetermined". */
export function componentText(c: ComponentSummary | null, status?: RatingStatus | null): string {
  if (!c) return "—";
  if (c.applicability === "applicable" && c.rate_pct !== null) return `${trimDecimal(c.rate_pct)}%`;
  if (status === "unsupported" && (c.applicability === "undetermined" || !c.applicability)) return "Not covered";
  return c.applicability ? APPLICABILITY[c.applicability] || "—" : "—";
}

function trimDecimal(v: string) {
  return v.includes(".") ? v.replace(/0+$/, "").replace(/\.$/, "") : v;
}

export type RatingView =
  | { kind: "none" }
  | { kind: "withheld" }
  | { kind: "refusal"; label: string }
  | { kind: "rated"; status: RatingStatus; od: string; tp: string };

/** What the UI may show for an analysis. Incomplete analyses never yield rates (the API sends none either). */
export function ratingView(a: AnalysisSummary | null): RatingView {
  if (!a) return { kind: "none" };
  if (!a.is_final) return { kind: "withheld" };
  if (a.outcome === "not_a_policy") return { kind: "refusal", label: "Not a motor policy" };
  if (a.outcome === "invalid_document") return { kind: "refusal", label: "Invalid document" };
  if (!a.rating_status) return { kind: "none" };
  return { kind: "rated", status: a.rating_status, od: componentText(a.od, a.rating_status), tp: componentText(a.tp, a.rating_status) };
}

export function formatDate(iso: string) {
  return new Date(iso).toLocaleDateString(undefined, { day: "2-digit", month: "short", year: "numeric" });
}

export function formatDateTime(iso: string) {
  return new Date(iso).toLocaleString(undefined, {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function firstName(email: string | null): string {
  const local = (email ?? "").split("@")[0].split(/[._+-]/)[0];
  return local ? local.charAt(0).toUpperCase() + local.slice(1) : "there";
}
