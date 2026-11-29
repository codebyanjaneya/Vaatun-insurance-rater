// Mirrors backend/app/api.py views (API v1). Keep in sync with job_view / analysis_summary / document_view.

export type JobStatus = "queued" | "processing" | "completed" | "partial" | "quota_blocked" | "failed";
export type Applicability = "applicable" | "not_applicable" | "not_payable" | "not_published" | "undetermined";
export type RatingStatus = "resolved" | "ambiguous" | "unsupported";

export interface ApiErrorBody {
  detail: { code: string; message: string } | string;
}

export interface Me {
  user_id: string;
  email: string | null;
  approved: boolean;
  external_processing: boolean;
  extraction_mode: "mock" | "replay" | "live";
  consent: { version: string; text: string; statements: string[] };
  limits: { max_upload_bytes: number; max_pages: number; max_uploads_per_day: number };
}

export interface DocumentInfo {
  id: string;
  filename: string;
  sha256: string;
  size_bytes: number;
  page_count: number;
  is_sample: boolean;
  created_at: string;
}

export interface Job {
  id: string;
  document_id: string;
  status: JobStatus;
  kind: "extract" | "reprocess"; // Retry re-runs a failed/partial job; Reprocess re-runs a completed document
  stage: string | null;
  progress: { stage?: string; done?: number; total?: number };
  attempts: number;
  max_attempts: number;
  error_code: string | null;
  error_message: string | null;
  resume_at: string | null;
  next_attempt_at: string | null;
  provider_blocked_until: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface ComponentSummary {
  rate_pct: string | null; // decimal as string, never a float
  applicability: Applicability | null;
}

/** Summary of an analysis. When is_final is false (incomplete extraction) every rate field is null. */
export interface AnalysisSummary {
  id: string;
  job_id: string | null; // null for clarification versions (no extraction ran)
  source: "extraction" | "clarification" | "reprocess";
  parent_analysis_id: string | null;
  reprocess_of: string | null; // reprocess versions: the version that was current when it was requested
  outcome: "rated" | "not_a_policy" | "invalid_document";
  is_final: boolean;
  display_status: "final" | "incomplete";
  rating_status: RatingStatus | null;
  confidence: "high" | "medium" | "low" | null;
  insurer_id: string | null;
  od: ComponentSummary | null;
  tp: ComponentSummary | null;
  engine_version: string | null;
  prompt_version: string | null;
  created_at: string;
  insurer_source: "extracted" | "user" | "manual_fixture" | "derived" | null;
  extraction_provider: string | null; // "mock" = local test data
}

export interface DocumentListItem extends DocumentInfo {
  latest_job: Job | null;
  analysis: AnalysisSummary | null;
}

export interface DocumentList {
  items: DocumentListItem[];
  next_cursor: string | null;
}

export interface DocumentDetail {
  document: DocumentInfo;
  jobs: Job[];
  analyses: AnalysisSummary[];
}

/** Full analysis. `result` is the engine's AnalysisResult; result.rating is null unless is_final. */
export interface AnalysisDetail extends AnalysisSummary {
  rating_withheld: string | null;
  result: Record<string, unknown> & { rating: Record<string, unknown> | null };
  /** questions this (newest, final) analysis can still answer, with the inputs to show (backend/app/clarify.py) */
  clarification_questions: ClarificationQuestion[];
  /** for a clarification version: what was asked and answered */
  clarification: { questions: string[]; answers: Record<string, Record<string, unknown>>; created_at: string } | null;
}

export interface ClarificationField {
  name: string;
  type: "choice" | "integer" | "text" | "rto_code" | "list" | "boolean";
  options?: string[];
  min?: number;
  max?: number;
  required_if?: Record<string, string>;
}

export interface ClarificationQuestion {
  dimension: string;
  question: string;
  fields: ClarificationField[];
}

export type ClarificationAnswers = Record<string, Record<string, unknown>>;

export interface UploadResponse {
  document: DocumentInfo;
  job: Job | null;
  duplicate: boolean;
}

export interface ConsentAnswers {
  consent_version: string;
  synthetic_or_deidentified: boolean;
  authorised_to_upload: boolean;
  storage_and_processing_understood: boolean;
}

/** Minimal processing-worker status (from heartbeat freshness); no infrastructure details. */
export interface WorkerStatus {
  status: "online" | "busy" | "unavailable" | "unknown";
  last_seen: string | null;
}
