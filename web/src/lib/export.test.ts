// Run: npm test. Built from the committed sample analyses; no network.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import type { AnalysisResult } from "./api/analysis-types.ts";
import type { AnalysisDetail, DocumentInfo } from "./api/types.ts";
import { EXPORT_SCHEMA, buildExport, exportFilename, scrub } from "./export.ts";

const sample = (name: string): AnalysisResult =>
  JSON.parse(readFileSync(new URL(`../../../docs/sample-analyses/${name}.json`, import.meta.url), "utf8"));

const doc: DocumentInfo = { id: "11111111-2222-3333-4444-555555555555", filename: "pvt car (1).pdf", sha256: "ab", size_bytes: 10,
  page_count: 4, is_sample: true, created_at: "2026-11-29T00:00:00Z" };

function detail(result: AnalysisResult, over: Partial<AnalysisDetail> = {}): AnalysisDetail {
  return {
    id: "aaaaaaaa-0000-0000-0000-000000000001", job_id: "bbbbbbbb-0000-0000-0000-000000000002", source: "extraction",
    parent_analysis_id: null, reprocess_of: null, outcome: "rated", is_final: true, display_status: "final",
    rating_status: result.rating?.status ?? null, confidence: null, insurer_id: result.rating?.insurer_id ?? null, od: null,
    tp: null, engine_version: "x", prompt_version: "y", created_at: "2026-11-29T01:00:00Z", insurer_source: null,
    extraction_provider: "groq", rating_withheld: null, result: result as unknown as AnalysisDetail["result"],
    clarification_questions: [], clarification: null, ...over,
  };
}

const ids = /aaaaaaaa-|bbbbbbbb-|11111111-2222/;

test("resolved samples export the stored rates with citations and a valid, versioned schema", () => {
  for (const [name, tp, cell] of [["pvt-car-satp-go-digit", "29.5000", "E293"], ["pvt-car-satp-tata-aig", "38.0000", "V511"]] as const) {
    const out = buildExport(detail(sample(name)), doc, 1);
    const text = JSON.stringify(out);
    assert.deepEqual(JSON.parse(text), out, "round-trips as JSON");
    assert.equal(out.schema, EXPORT_SCHEMA);
    assert.equal(out.rating!.status, "resolved");
    assert.equal(out.rating!.third_party.rate_pct, tp);
    assert.equal(out.rating!.own_damage.applicability, "not_applicable");
    assert.equal(out.rating!.own_damage.rate_pct, null);
    assert.ok(out.rating!.third_party.citations.some((c) => c.cells === cell));
    assert.ok(out.rating!.decision_trace.length > 3);
    assert.doesNotMatch(text, ids, "no internal identifiers");
  }
});

test("ambiguous samples never present a candidate rate as the commission", () => {
  for (const name of ["pvt-car-comprehensive-hdfc-ergo", "pvt-car-comprehensive-reliance"]) {
    const out = buildExport(detail(sample(name)), doc, 1);
    assert.equal(out.rating!.status, "ambiguous");
    assert.equal(out.rating!.own_damage.rate_pct, null);
    assert.equal(out.rating!.third_party.rate_pct, null);
    assert.ok(out.rating!.possible_outcomes.length > 1);
    assert.ok(out.rating!.possible_outcomes.every((p) => p.not_a_result === true));
  }
});

test("provider organisation ids, tokens, keys and signed links are removed", () => {
  const out = JSON.stringify(buildExport(detail(sample("pvt-car-comprehensive-reliance")), doc, 1));
  assert.doesNotMatch(out, /org_[A-Za-z0-9]{6,}/);
  assert.equal(scrub("see https://x.supabase.co/storage/v1/object/sign/p/a.pdf?token=eyJabc"), "see [link removed]");
  assert.equal(scrub("Authorization: Bearer abc.def.ghi"), "Authorization: Bearer [removed]");
  assert.equal(scrub("key gsk_abcdefghijklmnop"), "key [key removed]");
});

test("an incomplete analysis never exports a withheld rating", () => {
  const res = sample("pvt-car-satp-go-digit");
  const out = buildExport(detail(res, { is_final: false, display_status: "incomplete", rating_withheld: "Extraction incomplete" }), doc, 2);
  assert.equal(out.rating, null);
  assert.equal(out.rating_withheld, "Extraction incomplete");
  assert.equal(out.explanation.tone, "withheld");
  assert.doesNotMatch(JSON.stringify(out.explanation), /29\.5/);
});

test("unsupported analyses and clarification provenance", () => {
  const res = sample("pvt-car-satp-go-digit");
  const unsupported = { ...res, rating: { ...res.rating!, status: "unsupported" as const } };
  const out = buildExport(detail(unsupported, { source: "clarification",
    clarification: { questions: ["Fuel?"], answers: { fuel: { fuel: "petrol" } }, created_at: "2026-11-29T02:00:00Z" } }), doc, 3);
  assert.equal(out.rating!.status, "unsupported");
  assert.equal(out.analysis.source, "clarification");
  assert.equal(out.analysis.version, 3);
  assert.deepEqual(out.clarification!.answers, { fuel: { fuel: "petrol" } });
});

test("filename is safe and names the version", () => {
  assert.equal(exportFilename(doc, 2, "json"), "pvt-car-1-analysis-v2.json");
});
