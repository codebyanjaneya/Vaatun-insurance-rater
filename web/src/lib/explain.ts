// Plain-language presentation of the deterministic rating result. Everything here is read from the stored engine
// output (rating, facts, trace, citations); nothing is computed, inferred or generated.
import type { AnalysisResult, Citation, ComponentRate, RatingResult } from "./api/analysis-types.ts";
import { FIELD_LABEL, basename, distinct, formatValue, getFact, rateText } from "./facts.ts";
import { insurerLabel } from "./format.ts";

// Readable names for the engine's scenario dimensions; the raw keys stay unchanged in the data and decision trace.
const CONDITION_LABELS: Record<string, string> = {
  interp_rate_base: "Grid reading: commission applies to",
  interp_slab_basis: "Grid reading: premium slab measured on",
  business_type: "Business type",
  policy_type: "Policy type",
  hdfc_zone: "HDFC zone",
  has_ncb: "No claim bonus present",
  has_addons: "Add-ons present",
  tata_type: "Tata AIG vehicle type",
  tata_cluster: "Tata AIG cluster (from RTO location)",
  age: "Vehicle age (years)",
  rto_code: "RTO code",
};

export function conditionLabel(key: string): string {
  if (CONDITION_LABELS[key]) return CONDITION_LABELS[key];
  if (FIELD_LABEL[key]) return FIELD_LABEL[key];
  if (key.startsWith("interp_")) return `Grid reading (${key.slice(7).replace(/_/g, " ")})`;
  return key.replace(/_/g, " ");
}

export function plural(n: number, word: string, many = `${word}s`): string {
  return `${n} ${n === 1 ? word : many}`;
}

const ITEM = /'([^']*)'|"([^"]*)"|(-?[\d.]+)/g;

function items(body: string): string[] {
  return [...body.matchAll(ITEM)].map((m) => m[1] ?? m[2] ?? m[3]);
}

function label(token: string): string {
  return /^[a-z][a-z0-9]*(_[a-z0-9]+)+$|^[a-z]+$/.test(token) && (CONDITION_LABELS[token] || FIELD_LABEL[token])
    ? conditionLabel(token).toLowerCase()
    : token;
}

/** Display text for engine explanations, including results stored before the engine wrote plain lists: Python
 * list/set/dict reprs become plain lists, engine field ids become labels, snake_case enum words become words.
 * Grid labels (e.g. 'UP_Bad', 'Petrol>1000') are kept exactly as written in the source. */
export function readable(text: string | null | undefined): string {
  if (!text) return "";
  let s = text
    // {'k': 'v', 'k2': 'v2'} -> k=v, k2=v2
    .replace(/\{((?:\s*'[^']*'\s*:\s*(?:'[^']*'|-?[\d.]+)\s*,?)+)\}/g, (_, body: string) =>
      [...body.matchAll(/'([^']*)'\s*:\s*(?:'([^']*)'|(-?[\d.]+))/g)].map((m) => `${m[1]}=${m[2] ?? m[3]}`).join(", "))
    // ['a', 'b'] / {'a'} / [511] -> a, b
    .replace(/[[{]((?:\s*(?:'[^']*'|"[^"]*"|-?[\d.]+)\s*,?)+)[\]}]/g, (_, body: string) => items(body).map(label).join(", "))
    .replace(/period label only is available/g, "period label is available");
  // engine ids outside quotes: "interp_rate_base (interpretation)" -> readable label
  s = s.replace(/(^|[\s(,:])([a-z][a-z0-9]*(?:_[a-z0-9]+)+)(?=$|[\s),.;:])/g, (_, pre: string, tok: string) =>
    pre + (CONDITION_LABELS[tok] || FIELD_LABEL[tok] ? conditionLabel(tok).toLowerCase() : tok.replace(/_/g, " ")));
  return s;
}

/** A grid cell reference: "4W SATP!E293" or "page 1 · rate tables · row 'X'". */
export function cellRef(c: Citation): string {
  if (c.kind === "xlsx") return c.sheet ? `${c.sheet}${c.cells ? `!${c.cells}` : ""}` : c.cells ?? "";
  return [c.page ? `page ${c.page}` : null, c.row].filter(Boolean).join(" · ");
}

export type Point = { label: string; text: string; detail?: string };
export type Explanation = {
  tone: "resolved" | "ambiguous" | "unsupported" | "withheld";
  headline: string;
  points: Point[];
  gaps: string[];
};

function gridCells(rate: ComponentRate): Citation[] {
  return rate.citations.filter((c) => c.kind === "xlsx" || c.kind === "pdf");
}

/** What the grid states about the rate itself, without assuming a calculation basis. */
export function basisText(rate: ComponentRate): string | null {
  const parts: string[] = [];
  if (rate.premium_basis) {
    parts.push(/not stated/i.test(rate.premium_basis)
      ? "The grid does not state which premium this rate is applied to; no calculation basis is assumed"
      : `The grid applies it to: ${rate.premium_basis}`);
  }
  const max = rate.note?.match(/'([^']+)' is labelled as a maximum/);
  if (max) parts.push(`The column '${max[1]}' is published as a maximum (upper-limit) rate`);
  else if (rate.note) parts.push(readable(rate.note));
  return parts.length ? parts.join(". ") + "." : null;
}

function componentPoint(name: string, rate: ComponentRate): Point | null {
  if (rate.applicability === "applicable" && rate.rate_pct !== null) {
    const cells = gridCells(rate);
    return {
      label: `${name} ${rateText(rate)}`,
      text: cells.length ? `Read from ${cells.map(cellRef).join("; ")}` : "Rate from the supplied grid",
      detail: cells[0]?.quote ? `Grid row: ${readable(cells[0].quote)}` : undefined,
    };
  }
  if (rate.applicability === "not_applicable") return { label: `${name} not applicable`, text: readable(rate.note) || "This component is not part of the policy" };
  if (rate.applicability === "not_payable") return { label: `${name} not payable`, text: readable(rate.note) || "The grid pays commission on the other component only" };
  if (rate.applicability === "not_published") return { label: `${name} not published`, text: readable(rate.note) || "The grid publishes no rate for this component" };
  return null;
}

const MATCH_STAGES = new Set(["routing", "mapping", "lookup", "exclusion", "invariance"]);
const COVERED = new Set(["covered", "label_consistent"]);

function factText(result: AnalysisResult, key: string, kind: Parameters<typeof formatValue>[0]): string | null {
  const vals = distinct(getFact(result.facts, key));
  return vals.length === 1 ? formatValue(kind, vals[0].value) : null;
}

function provenance(result: AnalysisResult, rating: RatingResult, key: string): string {
  const fact = getFact(result.facts, key);
  if (fact && distinct(fact).length === 0) return "not stated in the policy";
  if (fact && distinct(fact).length > 1) return "conflicting values in the policy";
  if (key.startsWith("interp_") || rating.unresolved_interpretations.some((u) => u.startsWith(`${key}:`))) return "grid wording leaves this open";
  return "not determined by the evidence";
}

export function explainRating(result: AnalysisResult, isFinal: boolean, withheld: string | null): Explanation {
  const rating = isFinal ? result.rating : null;
  if (!rating) {
    const incomplete = result.extraction?.incomplete ?? [];
    return {
      tone: "withheld",
      headline: "No rate is shown because the policy could not be read completely.",
      points: withheld ? [{ label: "Reason", text: readable(withheld) }] : [],
      gaps: incomplete.map(readable),
    };
  }
  const points: Point[] = [];
  const insurer = insurerLabel(rating.insurer_id);
  if (insurer) points.push({ label: "Insurer", text: insurer, detail: rating.grid_source ? `Grid: ${basename(rating.grid_source)}` : undefined });
  const ptype = factText(result, "policy_type", "enum");
  if (ptype) points.push({ label: "Policy type", text: ptype });

  const gaps: string[] = [];
  const ga = rating.grid_applicability;
  if (ga && !COVERED.has(ga.status)) gaps.push(`Grid period: ${readable(ga.detail)}`);
  else if (ga?.status === "label_consistent") gaps.push(`Grid period not explicitly stated: ${readable(ga.detail)}`);

  if (rating.status === "resolved") {
    for (const p of [componentPoint("TP", rating.tp), componentPoint("OD", rating.od)]) if (p) points.push(p);
    const steps = [...rating.trace].sort((a, b) => a.order - b.order).filter((t) => MATCH_STAGES.has(t.stage) && t.stage !== "routing");
    if (steps.length) points.push({ label: "Conditions matched", text: steps.map((t) => readable(t.description)).join("\n") });
    gaps.push(...rating.warnings.map(readable));
    return {
      tone: "resolved",
      headline: `${insurer ?? "The insurer"}'s grid gives a single rate for this policy.`,
      points,
      gaps,
    };
  }

  if (rating.status === "ambiguous") {
    const decisive = rating.decisive_unknowns;
    if (decisive.length) {
      points.push({
        label: "What decides the rate",
        text: decisive.map((k) => `${conditionLabel(k)} (${provenance(result, rating, k)})`).join("; "),
      });
    }
    const outcomes = rating.candidates.length;
    if (outcomes > 1) points.push({ label: "Possible outcomes", text: `${plural(outcomes, "outcome")} are listed below; none of them is a result` });
    gaps.push(...rating.clarifications.map((q) => `Question for you: ${q}`));
    gaps.push(...rating.unresolved_interpretations.map((u) => `Unresolved grid wording: ${readable(u)}`));
    gaps.push(...rating.warnings.map(readable));
    return {
      tone: "ambiguous",
      headline: "The evidence does not decide a single rate, so none is given.",
      points,
      gaps,
    };
  }

  // unsupported: the grids do not cover the policy
  const why = rating.confidence.explanation.map(readable);
  const routing = rating.trace.find((t) => t.stage === "routing");
  if (routing && !insurer) points.push({ label: "Routing", text: readable(routing.description) });
  return {
    tone: "unsupported",
    headline: "The supplied grids do not cover this policy, so no commission rate can be determined.",
    points: [...points, ...why.map((w) => ({ label: "Reason", text: w }))],
    gaps: [...gaps, ...rating.warnings.map(readable)],
  };
}
