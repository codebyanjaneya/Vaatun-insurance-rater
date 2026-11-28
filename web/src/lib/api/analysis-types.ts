// Mirrors the engine's AnalysisResult JSON (extraction/pipeline.py, rater/schemas.py). Decimals arrive as strings.
import type { Applicability, RatingStatus } from "./types";

export interface Citation {
  source: string;
  kind: "xlsx" | "pdf" | "policy" | "reference";
  sheet: string | null;
  cells: string | null;
  page: number | null;
  row: string | null;
  field: string | null;
  quote: string | null;
}

export interface Evidence<T = unknown> {
  value: T;
  citations: Citation[];
}

/** Zero values = missing, one = known, several distinct = conflicting evidence. */
export interface Fact<T = unknown> {
  values: Evidence<T>[];
  confidence: "high" | "medium" | "low";
  source: "extracted" | "user" | "manual_fixture" | "derived";
  note: string | null;
}

export interface ComponentRate {
  applicability: Applicability;
  rate_pct: string | null;
  premium_basis: string | null;
  note: string | null;
  citations: Citation[];
}

export interface TraceStep {
  order: number;
  stage: string;
  description: string;
  data: Record<string, unknown>;
  citations: Citation[];
}

export interface Candidate {
  outcome: "rate" | "unsupported" | "undeterminable";
  od: ComponentRate;
  tp: ComponentRate;
  reason: string | null;
  assumptions: Record<string, string>[];
  trace: TraceStep[];
}

export interface FactIssue {
  field: string;
  kind: "missing" | "conflict" | "invalid";
  detail: string;
  citations: Citation[];
}

export interface GridApplicability {
  status: "covered" | "label_consistent" | "label_conflict" | "not_covered" | "unknown";
  detail: string;
  windows: { start: string | null; end: string | null; basis: string; citation: Citation }[];
  policy_dates: Record<string, string[]>;
}

export interface RatingResult {
  engine_version: string;
  document: string;
  insurer_id: string | null;
  grid_source: string | null;
  status: RatingStatus;
  od: ComponentRate;
  tp: ComponentRate;
  grid_applicability: GridApplicability | null;
  candidates: Candidate[];
  fact_issues: FactIssue[];
  decisive_unknowns: string[];
  clarifications: string[];
  unresolved_interpretations: string[];
  warnings: string[];
  confidence: { level: "high" | "medium" | "low"; explanation: string[] };
  trace: TraceStep[];
}

export interface ExtractionReport {
  status: "ok" | "partial" | "failed" | "not_a_policy";
  provider: string;
  model: string;
  prompt_version: string;
  issues: { field: string; page: number | null; detail: string }[];
  model_warnings: string[];
  incomplete: string[];
}

export type PolicyFacts = { document: string } & Record<string, Fact | string>;

export interface AnalysisResult {
  document: string;
  sha256: string | null;
  status: "rated" | "invalid_document" | "extraction_failed" | "not_a_policy";
  error: string | null;
  extraction: ExtractionReport | null;
  facts: PolicyFacts | null;
  rating: RatingResult | null; // always null for incomplete (non-final) analyses
}
