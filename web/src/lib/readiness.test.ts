// Run: npm test. Fixtures are the committed sample analyses; variants are derived from them in memory.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import type { AnalysisResult } from "./api/analysis-types.ts";
import { parseOption, ratingReadiness } from "./readiness.ts";

const sample = (name: string): AnalysisResult =>
  JSON.parse(readFileSync(new URL(`../../../docs/sample-analyses/${name}.json`, import.meta.url), "utf8"));
const cat = (r: ReturnType<typeof ratingReadiness>, key: string) => r.inputs?.find((i) => i.key === key)?.category;

test("parseOption keeps values that contain parentheses", () => {
  assert.deepEqual(parseOption("renewal (derived)"), { text: "renewal", provenance: "derived" });
  assert.deepEqual(parseOption("('Nil Depreciation', 'RSA (24/7)') (fact)"), { text: "('Nil Depreciation', 'RSA (24/7)')", provenance: "fact" });
});

test("Go Digit resolved TP: ready; unknown vehicle age is non-blocking; CPA discrepancy is not a rating input", () => {
  const r = ratingReadiness(sample("pvt-car-satp-go-digit"), true);
  assert.deepEqual(r.next, ["ready"]);
  assert.equal(cat(r, "age"), "missing_nonblocking");
  assert.equal(cat(r, "business_type"), "derived");
  assert.equal(cat(r, "rto_code"), "derived");   // derived from the printed registration (UP-78), cited to page 1
  assert.equal(cat(r, "cc"), "policy");
  assert.equal(r.counts!.required, 6);
  assert.equal(r.counts!.blocking, 0);
  assert.equal(r.counts!.available, 5);
  assert.ok(!r.inputs!.some((i) => i.key === "cpa_opted"), "CPA is not a rating input for this grid");
  assert.ok(r.otherFacts.notUsedFound > 0, "facts found but not needed by this grid are counted");
  assert.ok(r.inputs!.find((i) => i.key === "cc")!.citations.length > 0, "policy facts link to PDF evidence");
});

test("Tata AIG resolved TP: rate invariant despite unknown add-ons, NCB and vehicle type", () => {
  const r = ratingReadiness(sample("pvt-car-satp-tata-aig"), true);
  assert.deepEqual(r.next, ["ready"]);
  for (const k of ["has_addons", "has_ncb", "tata_type"]) assert.equal(cat(r, k), "missing_nonblocking", k);
  assert.equal(r.counts!.nonBlocking, 3);
  assert.equal(r.counts!.blocking, 0);
});

test("HDFC ERGO: grid interpretation required, no policy clarification asked", () => {
  const r = ratingReadiness(sample("pvt-car-comprehensive-hdfc-ergo"), true);
  assert.deepEqual(r.next, ["interpretation"]);
  assert.equal(cat(r, "interp_rate_base"), "interpretation_open");
  assert.equal(cat(r, "interp_slab_basis"), "interpretation_open");
  assert.equal(r.counts!.blocking, 0);
});

test("Reliance: missing fuel needs clarification and grid wording needs interpretation", () => {
  const r = ratingReadiness(sample("pvt-car-comprehensive-reliance"), true);
  assert.deepEqual(r.next, ["clarification", "interpretation"]);
  assert.equal(cat(r, "fuel"), "missing_blocking");
  assert.equal(cat(r, "interp_H3"), "interpretation_open");
  assert.equal(cat(r, "interp_H4"), "interpretation_settled", "a reading that cannot change the rate is not open");
  assert.equal(r.counts!.blocking, 1);
});

test("Goa-style policy before and after clarification of the fuel type", () => {
  const base = sample("pvt-car-satp-go-digit");
  const rating = structuredClone(base.rating!);
  const enumStep = rating.trace.find((t) => t.stage === "enumeration")!;
  (enumStep.data.dimensions as Record<string, string[]>).fuel = ["petrol (unknown)", "diesel (unknown)"];
  const before: AnalysisResult = { ...base, rating: { ...rating, status: "ambiguous", decisive_unknowns: ["fuel"],
    clarifications: ["What is the vehicle's fuel type?"] } };
  const b = ratingReadiness(before, true);
  assert.deepEqual(b.next, ["clarification"]);
  assert.equal(cat(b, "fuel"), "missing_blocking");

  const facts = structuredClone(base.facts!) as Record<string, unknown>;
  facts.fuel = { values: [{ value: "petrol", citations: [] }], confidence: "high", source: "user", note: "provided by the user" };
  const after: AnalysisResult = { ...base, facts: facts as AnalysisResult["facts"] };
  const a = ratingReadiness(after, true);
  assert.deepEqual(a.next, ["ready"]);
  assert.equal(cat(a, "fuel"), "user");
  assert.equal(a.counts!.user, 1);
});

test("unsupported, withheld and older analyses without recorded inputs", () => {
  const base = sample("pvt-car-satp-go-digit");
  const unsupported = ratingReadiness({ ...base, rating: { ...base.rating!, status: "unsupported" } }, true);
  assert.deepEqual(unsupported.next, ["unsupported"]);

  assert.deepEqual(ratingReadiness(base, false).next, ["incomplete"], "non-final analysis: rating withheld");
  assert.equal(ratingReadiness(base, false).counts, null);

  const old = ratingReadiness({ ...base, rating: { ...base.rating!, trace: base.rating!.trace.filter((t) => t.stage !== "enumeration") } }, true);
  assert.deepEqual(old.next, ["ready"]);
  assert.equal(old.inputs, null, "no invented denominator when the inputs are not recorded");
  assert.equal(old.counts, null);
});

test("older results listing a missing policy fact as grid wording ask for clarification only", () => {
  const base = sample("pvt-car-satp-go-digit");
  const rating = structuredClone(base.rating!);
  (rating.trace.find((t) => t.stage === "enumeration")!.data.dimensions as Record<string, string[]>).policy_type =
    ["comprehensive (unknown)", "saod (unknown)", "satp (unknown)"];
  const r = ratingReadiness({ ...base, rating: { ...rating, status: "ambiguous", decisive_unknowns: ["policy_type"],
    clarifications: [], unresolved_interpretations: ["policy_type: comprehensive, saod, satp — grid has no mapping"] } }, true);
  assert.deepEqual(r.next, ["clarification"]);
});
