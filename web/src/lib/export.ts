// Sanitized, versioned export of ONE stored analysis version. Nothing is recalculated: rates, statuses and traces are
// copied from the stored result. Internal identifiers, URLs, tokens and provider account details are excluded.
import type { AnalysisResult, Citation, ComponentRate, RatingResult } from "./api/analysis-types.ts";
import type { AnalysisDetail, DocumentInfo } from "./api/types.ts";
import { explainRating } from "./explain.ts";
import { FIELD_LABEL, basename } from "./facts.ts";
import { ratingReadiness } from "./readiness.ts";

export const EXPORT_SCHEMA = "vaatun-rater/analysis-export";
export const EXPORT_SCHEMA_VERSION = "1.0";
export const EXPORT_NOTICE =
  "This export may contain policy information (facts and short quotes read from the policy). Share it only with " +
  "people authorised to see the policy.";

const SECRET_PATTERNS: [RegExp, string][] = [
  [/\borg_[A-Za-z0-9]{6,}\b/g, "[organisation id removed]"],
  [/\bBearer\s+[A-Za-z0-9._~+/=-]+/gi, "Bearer [removed]"],
  [/\b(gsk|sk|sb_secret|sb_publishable)_[A-Za-z0-9_-]{8,}\b/g, "[key removed]"],
  [/\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b/g, "[token removed]"],
  [/https?:\/\/[^\s"')]+\?[^\s"')]+/g, "[link removed]"],   // signed URLs and anything with query parameters
];

export function scrub(text: string): string {
  return SECRET_PATTERNS.reduce((s, [re, rep]) => s.replace(re, rep), text);
}

/** Deep copy with every string scrubbed. */
export function scrubDeep<T>(v: T): T {
  if (typeof v === "string") return scrub(v) as T;
  if (Array.isArray(v)) return v.map(scrubDeep) as T;
  if (v && typeof v === "object") return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, scrubDeep(x)])) as T;
  return v;
}

const cite = (c: Citation) => ({
  source: basename(c.source),
  kind: c.kind,
  ...(c.sheet ? { sheet: c.sheet } : {}),
  ...(c.cells ? { cells: c.cells } : {}),
  ...(c.page ? { page: c.page } : {}),
  ...(c.row ? { row: c.row } : {}),
  ...(c.field ? { field: c.field } : {}),
  ...(c.quote ? { quote: c.quote } : {}),
});

const component = (r: ComponentRate) => ({
  applicability: r.applicability, // applicable | not_applicable | not_payable | not_published | undetermined
  rate_pct: r.applicability === "applicable" ? r.rate_pct : null,
  premium_basis: r.premium_basis,
  note: r.note,
  citations: r.citations.map(cite),
});

function ratingBlock(r: RatingResult) {
  return {
    status: r.status,
    insurer_id: r.insurer_id,
    grid: r.grid_source ? basename(r.grid_source) : null,
    own_damage: component(r.od),
    third_party: component(r.tp),
    confidence: r.confidence,
    grid_applicability: r.grid_applicability ? { status: r.grid_applicability.status, detail: r.grid_applicability.detail } : null,
    decisive_unknowns: r.decisive_unknowns,
    unresolved_interpretations: r.unresolved_interpretations,
    clarification_questions: r.clarifications,
    fact_issues: r.fact_issues.map((i) => ({ field: i.field, kind: i.kind, detail: i.detail, citations: i.citations.map(cite) })),
    warnings: r.warnings,
    // what the grid would pay under each condition set; never a result
    possible_outcomes: r.status === "ambiguous"
      ? r.candidates.map((c) => ({
          not_a_result: true,
          outcome: c.outcome,
          conditions: c.assumptions,
          own_damage: component(c.od),
          third_party: component(c.tp),
          reason: c.reason,
        }))
      : [],
    decision_trace: [...r.trace].sort((a, b) => a.order - b.order)
      .map((t) => ({ order: t.order, stage: t.stage, description: t.description, data: t.data, citations: t.citations.map(cite) })),
    engine_version: r.engine_version,
  };
}

export function buildExport(analysis: AnalysisDetail, doc: DocumentInfo, version: number, now = new Date()) {
  const result = analysis.result as unknown as AnalysisResult;
  const rating = analysis.is_final ? result.rating : null;   // a withheld rating is never exported
  const ext = result.extraction;
  const facts = Object.fromEntries(
    Object.entries(result.facts ?? {}).filter(([k, v]) => k !== "document" && typeof v === "object").map(([k, f]) => {
      const fact = f as Exclude<typeof f, string>;
      return [k, { label: FIELD_LABEL[k] ?? k, values: fact.values.map((e) => ({ value: e.value, citations: e.citations.map(cite) })),
        confidence: fact.confidence, source: fact.source, note: fact.note }];
    }),
  );
  const readiness = ratingReadiness(result, analysis.is_final);
  const out = {
    schema: EXPORT_SCHEMA,
    schema_version: EXPORT_SCHEMA_VERSION,
    generated_at: now.toISOString(),
    notice: EXPORT_NOTICE,
    document: {
      filename: doc.filename,
      page_count: doc.page_count,
      size_bytes: doc.size_bytes,
      sha256: doc.sha256,
      challenge_sample: doc.is_sample,
      uploaded_at: doc.created_at,
    },
    analysis: {
      version,
      source: analysis.source, // extraction | clarification | reprocess
      created_at: analysis.created_at,
      outcome: analysis.outcome,
      final: analysis.is_final,
      engine_version: analysis.engine_version,
      prompt_version: analysis.prompt_version,
    },
    provenance: ext ? {
      extraction_provider: ext.provider, // groq | groq-replay (saved results) | mock (test data)
      model: ext.model,
      extraction_status: ext.status,
      incomplete_parts: ext.incomplete,
      extraction_issues: ext.issues,
    } : null,
    rating: rating ? ratingBlock(rating) : null,
    rating_withheld: analysis.is_final ? null : (analysis.rating_withheld ?? "Rating withheld: extraction incomplete"),
    facts,
    clarification: analysis.clarification
      ? { questions: analysis.clarification.questions, answers: analysis.clarification.answers, answered_at: analysis.clarification.created_at }
      : null,
    explanation: explainRating(result, analysis.is_final, analysis.rating_withheld),
    readiness: { next_steps: readiness.next, counts: readiness.counts, inputs: readiness.inputs?.map(({ citations, ...i }) => ({ ...i, citations: citations.map(cite) })) ?? null },
  };
  return scrubDeep(out);
}

export function exportFilename(doc: DocumentInfo, version: number, ext: "json" | "pdf") {
  const stem = doc.filename.replace(/\.pdf$/i, "").replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 80) || "policy";
  return `${stem}-analysis-v${version}.${ext}`;
}

export function downloadJson(data: unknown, filename: string) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
