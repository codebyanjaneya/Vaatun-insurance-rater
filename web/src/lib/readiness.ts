// Rating readiness: is the available information sufficient to determine the rate? Read entirely from the stored
// engine output. The set of rating inputs comes from the engine's own "enumeration" trace step (the dimensions the
// selected insurer's grid adapter evaluated, each with its provenance); whether a gap blocks the rate comes from
// rating.decisive_unknowns. No insurer rule is restated here.
import type { AnalysisResult, Citation } from "./api/analysis-types.ts";
import { conditionLabel, readable } from "./explain.ts";
import { distinct, formatValue, getFact, SECTIONS } from "./facts.ts";

export type InputCategory =
  | "policy"          // stated in the policy (engine provenance "fact")
  | "user"            // supplied by the user in a clarification
  | "derived"         // derived by the engine from other facts or an external reference
  | "missing_blocking"
  | "missing_nonblocking" // unknown, but the rate is the same for every possible value
  | "conflict"
  | "interpretation_open"
  | "interpretation_settled"; // grid wording with several readings that all give the same rate

export interface RatingInput {
  key: string;
  label: string;
  value: string;          // display text ("" when unknown)
  options: number;        // how many values the engine evaluated
  category: InputCategory;
  citations: Citation[];  // policy evidence for the fact, when the input is a policy field
}

export type NextStep = "ready" | "clarification" | "interpretation" | "unsupported" | "incomplete";

export interface Readiness {
  next: NextStep[];
  inputs: RatingInput[] | null;   // null: the analysis does not record its rating inputs -> categorical only
  counts: {
    required: number;     // rating inputs of the selected grid (grid readings excluded)
    available: number;
    policy: number;
    derived: number;
    user: number;
    nonBlocking: number;
    blocking: number;
    conflicts: number;
    interpretations: number;
    openInterpretations: number;
  } | null;
  otherFacts: { notUsedMissing: string[]; notUsedFound: number };
}

const FACT_KEYS = new Set(SECTIONS.flatMap((s) => s.fields.map((f) => f.key)));

/** "renewal (derived)" -> ["renewal", "derived"]; values may themselves contain parentheses. */
export function parseOption(s: string): { text: string; provenance: string } {
  const m = s.match(/^([\s\S]*) \((\w+)\)$/);
  return m ? { text: m[1], provenance: m[2] } : { text: s, provenance: "fact" };
}

const ENUM_KEYS = new Set(["policy_type", "fuel", "vehicle_category"]);

function displayValue(text: string, key = ""): string {
  if (text === "None") return "";
  if (ENUM_KEYS.has(key)) return formatValue("enum", text);
  if (text === "True") return "Yes";
  if (text === "False") return "No";
  const tuple = text.match(/^\(([\s\S]*)\)$/);
  return readable(tuple ? `[${tuple[1]}]` : text).replace(/_/g, " ");
}

export function ratingReadiness(result: AnalysisResult, isFinal: boolean): Readiness {
  const otherFacts = { notUsedMissing: [] as string[], notUsedFound: 0 };
  const rating = isFinal ? result.rating : null;
  if (!rating) return { next: ["incomplete"], inputs: null, counts: null, otherFacts };

  const decisive = new Set(rating.decisive_unknowns);
  const step = rating.trace.find((t) => t.stage === "enumeration");
  const dims = step?.data?.dimensions as Record<string, string[]> | undefined;

  let inputs: RatingInput[] | null = null;
  if (dims && typeof dims === "object") {
    inputs = Object.entries(dims).map(([key, raw]) => {
      const opts = (Array.isArray(raw) ? raw : []).map(parseOption);
      const provs = new Set(opts.map((o) => o.provenance));
      const fact = FACT_KEYS.has(key) ? getFact(result.facts, key) : null;
      const known = opts.filter((o) => o.text !== "None");
      let category: InputCategory;
      if (provs.has("interpretation")) category = decisive.has(key) ? "interpretation_open" : "interpretation_settled";
      else if (provs.has("conflict")) category = decisive.has(key) ? "conflict" : "missing_nonblocking";
      else if (provs.has("unknown")) category = decisive.has(key) ? "missing_blocking" : "missing_nonblocking";
      else if (fact?.source === "user") category = "user";
      else if (provs.has("derived") || provs.has("external") || fact?.source === "derived") category = "derived";
      else category = "policy";
      const single = opts.length === 1 && known.length === 1;
      return {
        key,
        label: conditionLabel(key),
        value: single || category === "policy" || category === "user" || category === "derived"
          ? known.map((o) => displayValue(o.text, key)).join(", ")
          : category.startsWith("interpretation") ? opts.map((o) => displayValue(o.text)).join(" / ") : "",
        options: opts.length,
        category,
        citations: fact ? distinct(fact).flatMap((v) => v.citations).filter((c) => c.kind === "policy") : [],
      };
    });
  }

  const usedKeys = new Set(inputs?.map((i) => i.key) ?? []);
  if (inputs) {
    for (const k of FACT_KEYS) {
      if (usedKeys.has(k)) continue;
      if (distinct(getFact(result.facts, k)).length) otherFacts.notUsedFound++;
      else otherFacts.notUsedMissing.push(conditionLabel(k));
    }
  }

  const facts = inputs?.filter((i) => !i.category.startsWith("interpretation")) ?? [];
  const n = (c: InputCategory) => facts.filter((i) => i.category === c).length;
  const interp = inputs?.filter((i) => i.category.startsWith("interpretation")) ?? [];
  const counts = inputs
    ? {
        required: facts.length,
        available: n("policy") + n("derived") + n("user"),
        policy: n("policy"),
        derived: n("derived"),
        user: n("user"),
        nonBlocking: n("missing_nonblocking"),
        blocking: n("missing_blocking"),
        conflicts: n("conflict"),
        interpretations: interp.length,
        openInterpretations: interp.filter((i) => i.category === "interpretation_open").length,
      }
    : null;

  const next: NextStep[] = [];
  if (rating.status === "resolved") next.push("ready");
  else if (rating.status === "unsupported") next.push("unsupported");
  else {
    // ambiguous: a missing/conflicting policy fact can be clarified; grid wording cannot be settled with policy facts
    const factGap = rating.clarifications.length > 0 || facts.some((i) => i.category === "missing_blocking" || i.category === "conflict");
    // grid wording counts only where it is not a policy fact already shown as blocking (older results listed some there)
    const blockingFacts = new Set(facts.filter((i) => i.category === "missing_blocking" || i.category === "conflict").map((i) => i.key));
    const gridGap = interp.some((i) => i.category === "interpretation_open")
      || rating.unresolved_interpretations.some((u) => !blockingFacts.has(u.split(":")[0]));
    if (factGap) next.push("clarification");
    if (gridGap) next.push("interpretation");
    if (!next.length) next.push(rating.clarifications.length ? "clarification" : "interpretation");
  }
  return { next, inputs, counts, otherFacts };
}
