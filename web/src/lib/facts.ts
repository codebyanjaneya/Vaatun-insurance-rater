import type { Citation, ComponentRate, Fact, PolicyFacts } from "@/lib/api/analysis-types";

export type FieldKind = "text" | "money" | "percent" | "int" | "bool" | "date" | "month" | "list" | "enum";
export interface FieldDef {
  key: string;
  label: string;
  kind: FieldKind;
}

// Sections and labels for the engine's PolicyFacts fields (rater/schemas.py).
export const SECTIONS: { title: string; fields: FieldDef[] }[] = [
  {
    title: "General information",
    fields: [
      { key: "insurer", label: "Insurer", kind: "text" },
      { key: "previous_insurer", label: "Previous insurer", kind: "text" },
      { key: "policy_type", label: "Policy type", kind: "enum" },
      { key: "policy_start", label: "Policy start", kind: "date" },
      { key: "issue_date", label: "Issue date", kind: "date" },
      { key: "brand_new", label: "Brand-new vehicle", kind: "bool" },
      { key: "od_term_years", label: "OD term (years)", kind: "int" },
      { key: "cpa_opted", label: "Compulsory PA opted", kind: "bool" },
    ],
  },
  {
    title: "Vehicle details",
    fields: [
      { key: "vehicle_category", label: "Category", kind: "enum" },
      { key: "make", label: "Make", kind: "text" },
      { key: "model", label: "Model", kind: "text" },
      { key: "variant", label: "Variant", kind: "text" },
      { key: "fuel", label: "Fuel", kind: "enum" },
      { key: "cc", label: "Engine capacity (cc)", kind: "int" },
      { key: "mfg_year", label: "Manufacture year", kind: "int" },
      { key: "mfg_month", label: "Manufacture month", kind: "month" },
    ],
  },
  {
    title: "Registration",
    fields: [
      { key: "registration_number", label: "Registration number", kind: "text" },
      { key: "rto_code", label: "RTO code", kind: "text" },
      { key: "rto_location", label: "RTO location", kind: "text" },
      { key: "rto_state", label: "Registration state", kind: "text" },
    ],
  },
  {
    title: "Premium information",
    fields: [
      { key: "od_premium", label: "Own damage premium", kind: "money" },
      { key: "tp_premium", label: "Third party premium", kind: "money" },
      { key: "net_premium", label: "Net premium", kind: "money" },
      { key: "gross_premium", label: "Gross premium (incl. GST)", kind: "money" },
      { key: "ncb_percent", label: "No claim bonus", kind: "percent" },
      { key: "addons", label: "Add-on covers", kind: "list" },
    ],
  },
];

export const FIELD_LABEL: Record<string, string> = Object.fromEntries(
  SECTIONS.flatMap((s) => s.fields.map((f) => [f.key, f.label])),
);

const ENUMS: Record<string, string> = {
  comprehensive: "Comprehensive (package)",
  satp: "Stand-alone third party",
  saod: "Stand-alone own damage",
  private_car: "Private car",
  petrol: "Petrol",
  diesel: "Diesel",
  cng: "CNG",
  lpg: "LPG",
  electric: "Electric",
  hybrid: "Hybrid",
};

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
  "November", "December"];

/** Display text for one extracted value. 0 stays "0" (zero is a value, not "missing"). */
export function formatValue(kind: FieldKind, v: unknown): string {
  if (v === null || v === undefined) return "—";
  switch (kind) {
    case "money": {
      const n = Number(v);
      return Number.isFinite(n) ? `₹${n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : String(v);
    }
    case "percent":
      return `${trim(String(v))}%`;
    case "bool":
      return v === true ? "Yes" : v === false ? "No" : String(v);
    case "date":
      return typeof v === "string" ? new Date(`${v}T00:00:00`).toLocaleDateString(undefined, { day: "2-digit", month: "short", year: "numeric" }) : String(v);
    case "month":
      return typeof v === "number" && v >= 1 && v <= 12 ? MONTHS[v - 1] : String(v);
    case "list":
      return Array.isArray(v) ? (v.length ? v.join(", ") : "None printed") : String(v);
    case "enum":
      return ENUMS[String(v)] ?? String(v).replace(/_/g, " ");
    default:
      return String(v);
  }
}

function trim(s: string) {
  return s.includes(".") ? s.replace(/0+$/, "").replace(/\.$/, "") : s;
}

export function getFact(facts: PolicyFacts | null, key: string): Fact | null {
  const f = facts?.[key];
  return f && typeof f === "object" ? (f as Fact) : null;
}

/** Distinct values (same value printed twice = one value with both citations), like Fact.distinct(). */
export function distinct(f: Fact | null): { value: unknown; citations: Citation[] }[] {
  const seen = new Map<string, { value: unknown; citations: Citation[] }>();
  for (const ev of f?.values ?? []) {
    const k = JSON.stringify(ev.value);
    const cur = seen.get(k);
    if (cur) cur.citations.push(...ev.citations);
    else seen.set(k, { value: ev.value, citations: [...ev.citations] });
  }
  return [...seen.values()];
}

export function pagesOf(citations: Citation[]): number[] {
  return [...new Set(citations.map((c) => c.page).filter((p): p is number => typeof p === "number"))].sort((a, b) => a - b);
}

const APPLICABILITY: Record<string, string> = {
  not_applicable: "Not applicable",
  not_payable: "Not payable",
  not_published: "Not published",
  undetermined: "Undetermined",
};

/** Rate text: a percentage only when a rate applies; otherwise a label (never "0%"). For an unsupported rating
 * (or candidate) the open components read "Not covered". */
export function rateText(c: ComponentRate, unsupported = false): string {
  if (c.applicability === "applicable" && c.rate_pct !== null) return `${trim(c.rate_pct)}%`;
  if (unsupported && c.applicability === "undetermined") return "Not covered";
  return APPLICABILITY[c.applicability] ?? c.applicability;
}

export function basename(path: string) {
  return path.split("/").pop() ?? path;
}
