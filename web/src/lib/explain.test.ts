// Run: npm test (node --test with type stripping). Fixtures are the committed sample analyses.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import type { AnalysisResult } from "./api/analysis-types.ts";
import { basisText, explainRating, plural, readable } from "./explain.ts";

const sample = (name: string): AnalysisResult =>
  JSON.parse(readFileSync(new URL(`../../../docs/sample-analyses/${name}.json`, import.meta.url), "utf8"));

const REPR = /\[['"\d]|\{'|'\]|'\}/;

test("readable removes Python reprs and engine ids but keeps grid labels", () => {
  assert.equal(readable("resolved by rate invariance over ['age']"), "resolved by rate invariance over vehicle age (years)");
  assert.equal(readable("some extracted facts have reduced confidence: ['insurer', 'previous_insurer', 'vehicle_category']"),
    "some extracted facts have reduced confidence: insurer, previous insurer, category");
  assert.equal(readable("Segment for petrol 1086 cc: ['Petrol>1000']"), "Segment for petrol 1086 cc: Petrol>1000");
  assert.equal(readable("Pvtcar row [511] {'type': 'Compact', 'fuel': 'CNG'} NCB=All"), "Pvtcar row 511 type=Compact, fuel=CNG NCB=All");
  assert.equal(readable("Cluster 'UP_Bad' matches 4W SATP cluster label(s) ['UP_Bad']"), "Cluster 'UP_Bad' matches 4W SATP cluster label(s) UP_Bad");
  assert.equal(readable("Status resolved: OD not_applicable —, TP applicable 29.5%"), "Status resolved: OD not applicable —, TP applicable 29.5%");
  assert.equal(readable("only a file-name period label only is available"), "only a file-name period label is available");
  assert.equal(readable("outcome depends on: interp_rate_base (interpretation)"), "outcome depends on: grid reading: commission applies to (interpretation)");
});

test("plural", () => {
  assert.equal(plural(1, "reason"), "1 reason");
  assert.equal(plural(3, "reason"), "3 reasons");
});

test("maximum-rate wording never invents a calculation basis", () => {
  const t = basisText({ applicability: "applicable", rate_pct: "29.5", premium_basis: "not stated in the workbook ('Max CD2' column)", note: "'Max CD2' is labelled as a maximum", citations: [] });
  assert.match(t!, /does not state which premium/);
  assert.match(t!, /'Max CD2' is published as a maximum/);
  assert.equal(basisText({ applicability: "applicable", rate_pct: "38", premium_basis: "Net Premium (Pvtcar!F2)", note: null, citations: [] }),
    "The grid applies it to: Net Premium (Pvtcar!F2).");
});

test("Go Digit (resolved): TP 29.5% from 4W SATP!E293, OD not applicable", () => {
  const e = explainRating(sample("pvt-car-satp-go-digit"), true, null);
  assert.equal(e.tone, "resolved");
  const text = JSON.stringify(e);
  assert.match(text, /TP 29\.5%/);
  assert.match(text, /4W SATP!E293/);
  assert.match(text, /OD not applicable/);
  assert.match(text, /UP_Bad/);
  assert.doesNotMatch(e.points.map((p) => p.text + (p.detail ?? "")).join(" "), REPR);
});

test("Tata AIG (resolved): TP 38% from Pvtcar!V511 applied to net premium", () => {
  const e = explainRating(sample("pvt-car-satp-tata-aig"), true, null);
  assert.equal(e.tone, "resolved");
  const text = JSON.stringify(e);
  assert.match(text, /TP 38%/);
  assert.match(text, /Pvtcar!V511/);
  assert.match(text, /fuel=CNG/);
  assert.doesNotMatch(e.points.map((p) => p.text).join(" "), REPR);
});

test("HDFC ERGO and Reliance (ambiguous): no rate, decisive dimensions and open wording listed", () => {
  for (const name of ["pvt-car-comprehensive-hdfc-ergo", "pvt-car-comprehensive-reliance"]) {
    const e = explainRating(sample(name), true, null);
    assert.equal(e.tone, "ambiguous", name);
    assert.ok(e.points.some((p) => p.label === "What decides the rate"), name);
    assert.ok(e.gaps.some((g) => g.startsWith("Unresolved grid wording")), name);
    assert.doesNotMatch(JSON.stringify(e), /\d+(\.\d+)?%/, `${name} must not present a percentage as the result`);
  }
  const rel = explainRating(sample("pvt-car-comprehensive-reliance"), true, null);
  assert.ok(rel.gaps.some((g) => g.startsWith("Question for you")));
});

test("unsupported and withheld outcomes", () => {
  const base = sample("pvt-car-satp-go-digit");
  const unsupported: AnalysisResult = {
    ...base,
    rating: { ...base.rating!, status: "unsupported", insurer_id: "other:acme", candidates: [], warnings: [],
      confidence: { level: "high", explanation: ["grid evidence does not cover this policy: no grid for insurer"] } },
  };
  const u = explainRating(unsupported, true, null);
  assert.equal(u.tone, "unsupported");
  assert.ok(u.points.some((p) => p.text.includes("no grid for insurer")));

  const w = explainRating({ ...base, rating: null, extraction: { ...base.extraction!, status: "partial", incomplete: ["page 3"] } },
    false, "Extraction is incomplete");
  assert.equal(w.tone, "withheld");
  assert.deepEqual(w.gaps, ["page 3"]);
  assert.equal(explainRating(base, false, null).tone, "withheld", "a non-final analysis never shows a rating");
});
