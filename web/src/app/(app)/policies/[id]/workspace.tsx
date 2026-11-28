"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";
import {
  AlertTriangle, BookOpen, Car, CircleHelp, FileSearch, FileSpreadsheet, IdCard, IndianRupee, ListOrdered, Scale,
  ShieldAlert, ShieldCheck, type LucideIcon,
} from "lucide-react";

import { ErrorState, StatusPill } from "@/components/policy-ui";
import { PdfViewer } from "@/components/pdf-viewer";
import { Skeleton } from "@/components/ui/skeleton";
import type { AnalysisResult, Candidate, Citation, ComponentRate, RatingResult } from "@/lib/api/analysis-types";
import { ApiError, api } from "@/lib/api/client";
import type { AnalysisDetail, AnalysisSummary, DocumentInfo } from "@/lib/api/types";
import { FIELD_LABEL, SECTIONS, basename, distinct, formatValue, getFact, pagesOf, rateText } from "@/lib/facts";
import { RATING_STATUS, insurerLabel } from "@/lib/format";
import { errorText } from "@/lib/use-documents";
import { cn } from "@/lib/utils";

import { ClarificationForm } from "./clarification-form";

type JumpTo = (page: number) => void;

// ------------------------------------------------------------------ small building blocks

function Section({ icon: Icon, title, children, id }: { icon: LucideIcon; title: string; children: ReactNode; id?: string }) {
  return (
    <section id={id} className="rounded-md border bg-card">
      <h2 className="flex items-center gap-2 border-b px-4 py-2.5 text-[13px] font-medium text-primary">
        <Icon className="size-4" aria-hidden />
        {title}
      </h2>
      <div className="p-4">{children}</div>
    </section>
  );
}

function PageLinks({ citations, onJump }: { citations: Citation[]; onJump: JumpTo }) {
  const pages = pagesOf(citations.filter((c) => c.kind === "policy" || c.kind === "pdf"));
  if (!pages.length) return null;
  return (
    <span className="ml-1 inline-flex flex-wrap gap-1 align-middle">
      {pages.map((p) => (
        <button
          key={p}
          type="button"
          onClick={() => onJump(p)}
          title={citations.find((c) => c.page === p)?.quote ?? `Page ${p}`}
          className="rounded border px-1 text-[10px] leading-4 text-primary hover:bg-accent"
          aria-label={`Show page ${p} of the policy`}
        >
          p.{p}
        </button>
      ))}
    </span>
  );
}

function FactCell({ k, kind, label, result, onJump }: { k: string; kind: Parameters<typeof formatValue>[0]; label: string; result: AnalysisResult; onJump: JumpTo }) {
  const fact = getFact(result.facts, k);
  const vals = distinct(fact);
  return (
    <div className="min-w-0">
      <dt className="text-[11px] text-muted-foreground">
        {label}
        {fact?.source === "user" && (
          <span className="ml-1.5 rounded bg-accent px-1 py-px text-[10px] text-accent-foreground" title={fact.note ?? undefined}>
            Provided by you
          </span>
        )}
        {fact?.source === "derived" && (
          <span className="ml-1.5 rounded bg-muted px-1 py-px text-[10px] text-muted-foreground" title={fact.note ?? undefined}>
            Derived
          </span>
        )}
      </dt>
      <dd className="mt-0.5 text-sm">
        {vals.length === 0 ? (
          <span className="text-muted-foreground italic" title={fact?.note ?? undefined}>Not found</span>
        ) : vals.length === 1 ? (
          <>
            <span className="break-words">{formatValue(kind, vals[0].value)}</span>
            <PageLinks citations={vals[0].citations} onJump={onJump} />
          </>
        ) : (
          <div className="grid gap-1">
            <span className="text-xs font-medium text-amber-700">Conflicting values</span>
            {vals.map((v, i) => (
              <span key={i} className="break-words">
                {formatValue(kind, v.value)}
                <PageLinks citations={v.citations} onJump={onJump} />
              </span>
            ))}
          </div>
        )}
      </dd>
    </div>
  );
}

function RateBox({ title, rate, final, unsupported }: { title: string; rate: ComponentRate; final: boolean; unsupported: boolean }) {
  const applies = rate.applicability === "applicable" && rate.rate_pct !== null;
  return (
    <div className="rounded-md border p-4">
      <p className="text-xs text-muted-foreground">{title}</p>
      <p className={cn("mt-1 tabular-nums", applies ? "text-3xl font-light" : "text-lg text-muted-foreground")}>
        {final ? rateText(rate, unsupported) : "—"}
      </p>
      {rate.premium_basis && applies && <p className="mt-1 text-xs text-muted-foreground">Applied to: {rate.premium_basis}</p>}
      {rate.note && <p className="mt-1 text-xs text-muted-foreground">{rate.note}</p>}
    </div>
  );
}

function GridCitation({ c }: { c: Citation }) {
  const where = [c.sheet && `${c.sheet}${c.cells ? `!${c.cells}` : ""}`, c.page && `page ${c.page}`, c.row].filter(Boolean).join(" · ");
  return (
    <li className="grid gap-0.5 border-b py-2 last:border-b-0">
      <p className="text-xs font-medium break-words">{basename(c.source)}</p>
      {where && <p className="text-xs text-primary break-words">{where}</p>}
      {c.quote && <p className="text-xs text-muted-foreground break-words">“{c.quote}”</p>}
    </li>
  );
}

function uniqCitations(list: Citation[]) {
  const seen = new Set<string>();
  return list.filter((c) => {
    const k = JSON.stringify([c.source, c.sheet, c.cells, c.page, c.row]);
    if (seen.has(k)) return false;
    seen.add(k);
    return true;
  });
}

// ------------------------------------------------------------------ sections

function CommissionSection({ rating, final, withheld }: { rating: RatingResult | null; final: boolean; withheld: string | null }) {
  if (!final || !rating) {
    return (
      <Section icon={ShieldAlert} title="Commission rates">
        <p className="text-sm font-medium">Rates withheld</p>
        <p className="mt-1 text-sm text-muted-foreground">
          {withheld ?? "No commission rating is available for this document."}
        </p>
      </Section>
    );
  }
  const s = RATING_STATUS[rating.status];
  return (
    <Section icon={ShieldCheck} title="Commission rates">
      <div className="flex flex-wrap items-center gap-3">
        <StatusPill label={s.label} tone={s.tone} />
        {rating.insurer_id && <span className="text-sm text-muted-foreground">{insurerLabel(rating.insurer_id)}</span>}
        <span className="text-xs text-muted-foreground">Rating confidence: {rating.confidence.level}</span>
      </div>
      {rating.status === "ambiguous" && (
        <p className="mt-3 text-sm text-amber-700">
          The evidence supports more than one outcome, so no single rate is given. The possible outcomes and their
          conditions are listed below; none of them is a result.
        </p>
      )}
      {rating.status === "unsupported" && (
        <p className="mt-3 text-sm text-muted-foreground">
          The supplied rate grids do not cover this policy, so no commission rate can be determined.
        </p>
      )}
      <div className="mt-4 grid gap-3 @md:grid-cols-2">
        <RateBox title="Own damage (OD)" rate={rating.od} final={final} unsupported={rating.status === "unsupported"} />
        <RateBox title="Third party (TP)" rate={rating.tp} final={final} unsupported={rating.status === "unsupported"} />
      </div>
      {rating.confidence.explanation.length > 0 && (
        <div className="mt-4 text-xs text-muted-foreground">
          <p className="mb-1 font-medium text-foreground">Why this confidence</p>
          <ul className="list-disc space-y-1 pl-5">
            {rating.confidence.explanation.slice(0, 3).map((e, i) => <li key={i}><Expandable text={e} limit={160} /></li>)}
          </ul>
          {rating.confidence.explanation.length > 3 && (
            <details className="mt-1">
              <summary className="cursor-pointer text-primary">{rating.confidence.explanation.length - 3} more reasons</summary>
              <ul className="mt-1 list-disc space-y-1 pl-5">
                {rating.confidence.explanation.slice(3).map((e, i) => <li key={i}>{e}</li>)}
              </ul>
            </details>
          )}
        </div>
      )}
    </Section>
  );
}

/** Unique condition combinations of a candidate. The engine lists one assumption set per enumerated scenario, and
 * scenarios that differ only in non-decisive dimensions repeat the same decisive values; each distinct combination
 * is shown once (combinations are never merged into each other). */
// Readable names for the engine's scenario dimensions; the raw keys stay unchanged in the data and decision trace.
const CONDITION_LABELS: Record<string, string> = {
  interp_rate_base: "Grid reading: commission applies to",
  interp_slab_basis: "Grid reading: premium slab measured on",
  business_type: "Business type",
  policy_type: "Policy type",
  hdfc_zone: "HDFC zone",
  has_ncb: "No claim bonus present",
  has_addons: "Add-ons present",
  age: "Vehicle age (years)",
};

function conditionLabel(key: string): string {
  if (CONDITION_LABELS[key]) return CONDITION_LABELS[key];
  if (FIELD_LABEL[key]) return FIELD_LABEL[key];
  if (key.startsWith("interp_")) return `Grid reading (${key.slice(7).replace(/_/g, " ")})`;
  return key.replace(/_/g, " ");
}

function conditionValue(v: unknown): string {
  const s = String(v);
  if (s === "true" || s === "True") return "yes";
  if (s === "false" || s === "False") return "no";
  return s.replace(/_/g, " ");
}

function conditionSets(c: Candidate): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const a of c.assumptions) {
    const entries = Object.entries(a).sort(([x], [y]) => x.localeCompare(y));
    const key = JSON.stringify(entries);
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(entries.map(([k, v]) => `${conditionLabel(k)}: ${conditionValue(v)}`).join(" · "));
  }
  return out;
}

function Expandable({ text, limit = 120 }: { text: string; limit?: number }) {
  if (text.length <= limit) return <>{text}</>;
  return (
    <details>
      <summary className="cursor-pointer list-none">
        {text.slice(0, limit).trimEnd()}… <span className="text-primary">more</span>
      </summary>
      <p className="mt-1">{text}</p>
    </details>
  );
}

function ConditionList({ c }: { c: Candidate }) {
  const sets = conditionSets(c);
  if (!sets.length) return <>—</>;
  return (
    <ul className="grid gap-0.5">
      {sets.slice(0, 4).map((x) => <li key={x}>{x}</li>)}
      {sets.length > 4 && (
        <li>
          <details>
            <summary className="cursor-pointer text-primary">{sets.length - 4} more combinations</summary>
            <ul className="mt-1 grid gap-0.5">{sets.slice(4).map((x) => <li key={x}>{x}</li>)}</ul>
          </details>
        </li>
      )}
    </ul>
  );
}

function CandidatesSection({ rating }: { rating: RatingResult }) {
  if (rating.status !== "ambiguous" || rating.candidates.length < 2) return null;
  return (
    <Section icon={Scale} title="Possible outcomes (not a result)">
      <p className="mb-3 text-xs text-muted-foreground">
        Each row is what the grid would pay if its conditions were true. The policy evidence does not decide between
        them{rating.decisive_unknowns.length ? ` (decisive: ${rating.decisive_unknowns.join(", ")})` : ""}.
      </p>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[520px] text-sm">
          <thead>
            <tr className="border-b text-left text-[11px] text-muted-foreground">
              <th className="py-2 pr-3 font-medium">If</th>
              <th className="py-2 pr-3 font-medium">OD</th>
              <th className="py-2 pr-3 font-medium">TP</th>
              <th className="py-2 font-medium">Note</th>
            </tr>
          </thead>
          <tbody>
            {rating.candidates.map((c, i) => (
              <tr key={i} className="border-b align-top last:border-b-0">
                <td className="py-2 pr-3 text-xs"><ConditionList c={c} /></td>
                <td className="py-2 pr-3 text-xs tabular-nums">{c.outcome === "rate" ? rateText(c.od) : c.outcome === "unsupported" ? "Not covered" : "Undetermined"}</td>
                <td className="py-2 pr-3 text-xs tabular-nums">{c.outcome === "rate" ? rateText(c.tp) : c.outcome === "unsupported" ? "Not covered" : "Undetermined"}</td>
                <td className="py-2 text-xs text-muted-foreground">
                  <Expandable text={`${c.outcome === "rate" ? "" : c.outcome === "unsupported" ? "Not covered by the grid. " : "Undeterminable. "}${c.reason ?? ""}`} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Section>
  );
}

function IssuesSection({ result, rating }: { result: AnalysisResult; rating: RatingResult | null }) {
  const issues = rating?.fact_issues ?? [];
  const ga = rating?.grid_applicability;
  const warnings = rating?.warnings ?? [];
  const interp = rating?.unresolved_interpretations ?? [];
  const incomplete = result.extraction?.incomplete ?? [];
  if (!issues.length && !warnings.length && !interp.length && !incomplete.length && !ga) return null;
  return (
    <Section icon={AlertTriangle} title="Missing information and warnings">
      <div className="grid gap-4 text-sm">
        {incomplete.length > 0 && (
          <div>
            <p className="text-xs font-medium">Parts of the document were not extracted</p>
            <ul className="mt-1 list-disc pl-5 text-xs text-muted-foreground">{incomplete.map((x, i) => <li key={i}>{x}</li>)}</ul>
          </div>
        )}
        {issues.length > 0 && (
          <ul className="grid gap-1.5">
            {issues.map((f, i) => (
              <li key={i} className="flex gap-2 text-xs">
                <span className={cn("shrink-0 rounded px-1.5 py-0.5 font-medium", f.kind === "missing" ? "bg-muted" : "bg-amber-50 text-amber-700")}>
                  {f.kind}
                </span>
                <span><span className="font-medium">{FIELD_LABEL[f.field] ?? f.field}</span>: {f.detail}</span>
              </li>
            ))}
          </ul>
        )}
        {ga && (
          <div>
            <p className="text-xs font-medium">Grid validity: {ga.status.replace(/_/g, " ")}</p>
            <p className="mt-0.5 text-xs text-muted-foreground">{ga.detail}</p>
          </div>
        )}
        {interp.length > 0 && (
          <div>
            <p className="text-xs font-medium">Grid wording the source leaves open</p>
            <ul className="mt-1 list-disc pl-5 text-xs text-muted-foreground">{interp.map((x, i) => <li key={i}>{x}</li>)}</ul>
          </div>
        )}
        {warnings.length > 0 && (
          <ul className="list-disc pl-5 text-xs text-muted-foreground">{warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
        )}
      </div>
    </Section>
  );
}

function ClarificationSection({ analysis, rating, onDone }: { analysis: AnalysisDetail; rating: RatingResult | null; onDone: () => void }) {
  const questions = analysis.clarification_questions ?? [];
  const pendingQs = rating?.clarifications ?? [];
  if (!questions.length && !pendingQs.length && !analysis.clarification) return null;
  return (
    <Section icon={CircleHelp} title="Clarification">
      {analysis.clarification && (
        <div className="mb-4 rounded border bg-muted/30 p-3 text-xs">
          <p className="font-medium">This version uses facts you provided ({new Date(analysis.clarification.created_at).toLocaleString()})</p>
          <ul className="mt-1 list-disc pl-5 text-muted-foreground">
            {Object.entries(analysis.clarification.answers).flatMap(([dim, vals]) =>
              Object.entries(vals).map(([k, v]) => (
                <li key={`${dim}-${k}`}>{FIELD_LABEL[k] ?? k.replace(/_/g, " ")}: {Array.isArray(v) ? (v.length ? v.join(", ") : "none") : typeof v === "boolean" ? (v ? "Yes" : "No") : String(v).replace(/_/g, " ")}</li>
              )))}
          </ul>
        </div>
      )}
      {questions.length > 0 ? (
        <ClarificationForm analysisId={analysis.id} questions={questions} onDone={onDone} />
      ) : pendingQs.length > 0 ? (
        <div className="grid gap-1 text-sm">
          {pendingQs.map((q, i) => <p key={i}>{q}</p>)}
          <p className="text-xs text-muted-foreground">
            Questions can be answered on the newest version of this analysis only.
          </p>
        </div>
      ) : null}
    </Section>
  );
}

function PolicyEvidence({ result, onJump }: { result: AnalysisResult; onJump: JumpTo }) {
  const rows = SECTIONS.flatMap((s) => s.fields).flatMap((f) =>
    distinct(getFact(result.facts, f.key)).flatMap((v) =>
      v.citations.filter((c) => c.kind === "policy").map((c) => ({ f, v, c }))));
  if (!rows.length) return null;
  return (
    <Section icon={FileSearch} title="Policy evidence">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[520px] text-sm">
          <thead>
            <tr className="border-b text-left text-[11px] text-muted-foreground">
              <th className="py-2 pr-3 font-medium">Fact</th>
              <th className="py-2 pr-3 font-medium">Value</th>
              <th className="py-2 pr-3 font-medium">Page</th>
              <th className="py-2 font-medium">Printed as</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ f, v, c }, i) => (
              <tr key={i} className="border-b align-top last:border-b-0">
                <td className="py-2 pr-3 text-xs">{f.label}</td>
                <td className="py-2 pr-3 text-xs">{formatValue(f.kind, v.value)}</td>
                <td className="py-2 pr-3 text-xs">
                  {c.page ? (
                    <button type="button" onClick={() => onJump(c.page!)} className="text-primary hover:underline">p.{c.page}</button>
                  ) : "—"}
                </td>
                <td className="py-2 text-xs text-muted-foreground break-words">
                  {c.field && <span className="font-medium text-foreground">{c.field}: </span>}
                  {c.quote ? `“${c.quote}”` : "—"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Section>
  );
}

function GridEvidence({ rating }: { rating: RatingResult }) {
  const direct = uniqCitations([...rating.od.citations, ...rating.tp.citations].filter((c) => c.kind !== "policy"));
  const fromCandidates = rating.status === "ambiguous"
    ? uniqCitations(rating.candidates.flatMap((c) => [...c.od.citations, ...c.tp.citations]).filter((c) => c.kind !== "policy"))
    : [];
  if (!direct.length && !fromCandidates.length) return null;
  return (
    <Section icon={FileSpreadsheet} title="Rating grid evidence">
      {rating.grid_source && <p className="mb-2 text-xs text-muted-foreground">Grid: {basename(rating.grid_source)}</p>}
      {direct.length > 0 && <ul>{direct.map((c, i) => <GridCitation key={i} c={c} />)}</ul>}
      {fromCandidates.length > 0 && (
        <>
          <p className="mt-3 text-xs font-medium">Cells behind the possible outcomes</p>
          <ul>{fromCandidates.map((c, i) => <GridCitation key={i} c={c} />)}</ul>
        </>
      )}
    </Section>
  );
}

function TraceSection({ rating, onJump }: { rating: RatingResult; onJump: JumpTo }) {
  return (
    <Section icon={ListOrdered} title="Decision trace">
      <ol className="grid gap-1">
        {[...rating.trace].sort((a, b) => a.order - b.order).map((t) => (
          <li key={`${t.order}-${t.stage}`}>
            <details className="group rounded border px-3 py-2 open:bg-muted/30">
              <summary className="flex cursor-pointer list-none items-start gap-3 text-sm">
                <span className="w-6 shrink-0 text-xs text-muted-foreground tabular-nums">{t.order}.</span>
                <span className="w-20 shrink-0 text-[11px] tracking-wide text-primary uppercase">{t.stage}</span>
                <span className="min-w-0 flex-1">{t.description}</span>
              </summary>
              <div className="mt-2 grid gap-2 pl-9">
                {t.citations.length > 0 && (
                  <ul>
                    {t.citations.map((c, i) =>
                      c.kind === "policy" ? (
                        <li key={i} className="py-1 text-xs">
                          Policy {c.field ? `“${c.field}”` : ""}
                          {c.page && (
                            <button type="button" onClick={() => onJump(c.page!)} className="ml-1 text-primary hover:underline">p.{c.page}</button>
                          )}
                          {c.quote && <span className="text-muted-foreground"> — {c.quote}</span>}
                        </li>
                      ) : (
                        <GridCitation key={i} c={c} />
                      ),
                    )}
                  </ul>
                )}
                {Object.keys(t.data).length > 0 && (
                  <pre className="max-h-56 overflow-auto rounded bg-muted/60 p-2 text-[11px] leading-relaxed">
                    {JSON.stringify(t.data, null, 2)}
                  </pre>
                )}
              </div>
            </details>
          </li>
        ))}
      </ol>
    </Section>
  );
}

/** Keeps three different things apart: where the facts came from, whether extraction finished, and the engine's
 * confidence in the rating. */
function StatusStrip({ result, rating, isFinal }: { result: AnalysisResult; rating: RatingResult | null; isFinal: boolean }) {
  const ext = result.extraction;
  const mock = ext?.provider === "mock";
  const completeness = mock
    ? "Not applicable (nothing extracted)"
    : !ext
      ? "—"
      : ext.status === "ok"
        ? "Complete"
        : ext.status === "partial"
          ? `Incomplete (${ext.incomplete.length} part${ext.incomplete.length === 1 ? "" : "s"} unread)`
          : ext.status.replace(/_/g, " ");
  return (
    <dl className="grid gap-3 rounded-md border bg-card px-4 py-3 text-xs @xl:grid-cols-3">
      <div>
        <dt className="text-muted-foreground">Data source</dt>
        <dd className={cn("mt-0.5 font-medium", mock && "text-amber-700")}>
          {mock ? "Test data (mock, no extraction)" : ext?.provider === "groq-replay"
            ? `Replayed AI extraction (${ext.model}, saved results)` : ext ? `AI extraction (${ext.provider})` : "—"}
        </dd>
      </div>
      <div>
        <dt className="text-muted-foreground">Extraction completeness</dt>
        <dd className="mt-0.5 font-medium">{completeness}</dd>
      </div>
      <div>
        <dt className="text-muted-foreground">Rating confidence (engine)</dt>
        <dd className="mt-0.5 font-medium">{rating ? rating.confidence.level : isFinal ? "—" : "Withheld"}</dd>
      </div>
    </dl>
  );
}

// ------------------------------------------------------------------ workspace

const SECTION_ICONS: Record<string, LucideIcon> = {
  "General information": BookOpen,
  "Vehicle details": Car,
  Registration: IdCard,
  "Premium information": IndianRupee,
};

type State = { kind: "loading" } | { kind: "error"; error: ApiError } | { kind: "ready"; analysis: AnalysisDetail };

export function Workspace({ document: doc, versions, status, onClarified }: {
  document: DocumentInfo;
  versions: AnalysisSummary[];
  status: ReactNode;
  onClarified: () => void;
}) {
  const latestId = versions[versions.length - 1].id;
  const [selected, setSelected] = useState<{ latest: string; id: string }>({ latest: latestId, id: latestId });
  // a new version (after a clarification) becomes the one shown
  const analysisId = selected.latest === latestId ? selected.id : latestId;
  const [state, setState] = useState<State>({ kind: "loading" });
  const [page, setPage] = useState(1);
  const [tab, setTab] = useState<"analysis" | "document">("analysis");
  const [wide, setWide] = useState(false); // M2: wider document panel for dense pages

  const load = useCallback(() => {
    setState({ kind: "loading" });
    api.getAnalysis(analysisId).then(
      (analysis) => setState({ kind: "ready", analysis }),
      (e) => setState({ kind: "error", error: e instanceof ApiError ? e : new ApiError(0, "unknown", String(e)) }),
    );
  }, [analysisId]);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- initial data load
    load();
  }, [load]);

  const jump: JumpTo = (p) => {
    setPage(Math.min(Math.max(1, p), doc.page_count));
    setTab("document");                       // small screens: show the PDF at that page
  };

  let panel: ReactNode;
  if (state.kind === "loading") panel = <Skeleton className="h-[480px]" />;
  else if (state.kind === "error") panel = <div className="rounded-md border bg-card"><ErrorState message={errorText(state.error)} onRetry={load} /></div>;
  else {
    const a = state.analysis;
    const result = a.result as unknown as AnalysisResult;
    const rating = a.is_final ? result.rating : null;          // never read a rating from a non-final analysis
    panel = (
      <div className="grid gap-4 [&>*]:min-w-0">
        {result.extraction?.provider === "mock" && (
          <div className="rounded-md border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-800" role="note">
            <p className="font-medium">Test data: local mock extraction</p>
            <p className="mt-0.5 text-xs">
              No AI extraction was performed and no facts were read from this PDF. Any facts shown were provided by you;
              commission results here are computed only from those facts.
            </p>
          </div>
        )}
        <StatusStrip result={result} rating={rating} isFinal={a.is_final} />
        {status}
        {versions.length > 1 && (
          <div className="flex flex-wrap items-center gap-3 rounded-md border bg-card px-4 py-2.5 text-sm">
            <label htmlFor="version" className="text-xs text-muted-foreground">Analysis version</label>
            <select id="version" value={analysisId} onChange={(e) => setSelected({ latest: latestId, id: e.target.value })}
              className="h-8 max-w-full min-w-0 rounded-md border bg-card px-2 text-sm">
              {versions.map((v, i) => (
                <option key={v.id} value={v.id}>
                  {`v${i + 1} · ${v.source === "clarification" ? "with your answers" : v.source === "reprocess" ? "reprocessed from the policy" : "from the policy"} · ${new Date(v.created_at).toLocaleString()}`}
                  {v.id === latestId ? " (current)" : ""}
                </option>
              ))}
            </select>
            {analysisId !== latestId && <span className="text-xs text-amber-700">You are viewing an earlier version.</span>}
          </div>
        )}
        <CommissionSection rating={rating} final={a.is_final} withheld={a.rating_withheld} />
        {rating && <CandidatesSection rating={rating} />}
        <IssuesSection result={result} rating={rating} />
        <ClarificationSection analysis={a} rating={rating} onDone={onClarified} />
        {result.facts &&
          SECTIONS.map((s) => (
            <Section key={s.title} icon={SECTION_ICONS[s.title] ?? BookOpen} title={s.title}>
              <dl className="grid grid-cols-1 gap-x-6 gap-y-4 @sm:grid-cols-2 @2xl:grid-cols-3 @4xl:grid-cols-4">
                {s.fields.map((f) => <FactCell key={f.key} k={f.key} kind={f.kind} label={f.label} result={result} onJump={jump} />)}
              </dl>
            </Section>
          ))}
        <PolicyEvidence result={result} onJump={jump} />
        {rating && <GridEvidence rating={rating} />}
        {rating && <TraceSection rating={rating} onJump={jump} />}
        <p className="text-[11px] text-muted-foreground">
          Engine {a.engine_version ?? "—"} · extraction prompt {a.prompt_version ?? "—"}
        </p>
      </div>
    );
  }

  return (
    <div className="grid gap-3 lg:flex lg:h-full lg:min-h-0 lg:flex-col">
      <div role="tablist" aria-label="Workspace view" className="flex gap-1 lg:hidden">
        {(["analysis", "document"] as const).map((t) => (
          <button key={t} role="tab" type="button" aria-selected={tab === t} onClick={() => setTab(t)}
            className={cn("rounded-md border px-3 py-1.5 text-sm", tab === t ? "border-primary bg-primary text-primary-foreground" : "bg-card")}>
            {t === "analysis" ? "Analysis" : "Document"}
          </button>
        ))}
      </div>
      <div className={cn("grid gap-4 lg:min-h-0 lg:flex-1", wide ? "lg:grid-cols-[minmax(0,8fr)_minmax(0,4fr)]" : "lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]")}>
        <div className={cn("lg:block lg:h-full lg:min-h-0", tab === "document" ? "block h-[75svh]" : "hidden")}>
          <div className="h-full overflow-hidden rounded-md border">
            <PdfViewer documentId={doc.id} filename={doc.filename} pageCount={doc.page_count} page={page} onPageChange={setPage}
              wide={wide} onToggleWide={() => setWide((w) => !w)} />
          </div>
        </div>
        <div className={cn("min-w-0 lg:block lg:h-full lg:min-h-0 @container lg:overflow-y-auto lg:pr-1", tab === "analysis" ? "block" : "hidden")}>
          {panel}
        </div>
      </div>
    </div>
  );
}
