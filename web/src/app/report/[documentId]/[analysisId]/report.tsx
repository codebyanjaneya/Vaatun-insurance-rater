"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { ArrowLeft, FileJson, Printer, ShieldAlert } from "lucide-react";

import { Button } from "@/components/ui/button";
import type { AnalysisResult, Citation, ComponentRate, RatingResult } from "@/lib/api/analysis-types";
import { ApiError, api } from "@/lib/api/client";
import type { AnalysisDetail, DocumentDetail } from "@/lib/api/types";
import { cellRef, conditionLabel, explainRating, readable, basisText } from "@/lib/explain";
import { EXPORT_NOTICE, buildExport, downloadJson, exportFilename } from "@/lib/export";
import { SECTIONS, basename, distinct, formatValue, getFact, rateText } from "@/lib/facts";
import { RATING_STATUS, formatDateTime, insurerLabel } from "@/lib/format";
import { ratingReadiness } from "@/lib/readiness";
import { errorText } from "@/lib/use-documents";

const APPLICABILITY_TEXT: Record<string, string> = {
  not_applicable: "Not applicable: this component is not part of the policy",
  not_payable: "Not payable: the grid pays commission on the other component only",
  not_published: "Not published: the grid publishes no rate for this component",
  undetermined: "Undetermined: the evidence does not determine a rate",
};

const SOURCE_TEXT: Record<string, string> = {
  extraction: "from the policy",
  clarification: "with answers provided by the user",
  reprocess: "reprocessed from the policy",
};

function providerText(p?: string, model?: string) {
  if (p === "groq") return `Live Groq extraction (${model})`;
  if (p === "groq-replay") return `Saved Groq extraction, replayed (${model})`;
  if (p === "mock") return "Test data (mock provider, nothing extracted)";
  return p ?? "—";
}

function Section({ title, children, n }: { title: string; n: number; children: ReactNode }) {
  return (
    <section className="report-section mt-7">
      <h2 className="mb-2 border-b border-primary/40 pb-1 text-[13px] font-semibold tracking-wide text-primary uppercase">
        {n}. {title}
      </h2>
      {children}
    </section>
  );
}

function Table({ head, rows, widths }: { head: string[]; rows: ReactNode[][]; widths?: string[] }) {
  return (
    <table className="report-table w-full table-fixed border-collapse text-[11px] leading-snug">
      {widths && <colgroup>{widths.map((w, i) => <col key={i} style={{ width: w }} />)}</colgroup>}
      <thead>
        <tr className="border-b border-primary/30 text-left text-[10px] text-muted-foreground uppercase">
          {head.map((h) => <th key={h} className="py-1.5 pr-2 font-medium">{h}</th>)}
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={i} className="border-b align-top last:border-b-0">
            {r.map((c, j) => <td key={j} className="py-1.5 pr-2 break-words [overflow-wrap:anywhere]">{c}</td>)}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function citeText(c: Citation) {
  if (c.kind === "policy") return `Policy p.${c.page ?? "?"}${c.field ? ` · ${c.field}` : ""}${c.quote ? ` — “${c.quote}”` : ""}`;
  return `${basename(c.source)} · ${cellRef(c)}${c.quote ? ` — ${readable(c.quote)}` : ""}`;
}

function RateCell({ title, rate, rating }: { title: string; rate: ComponentRate; rating: RatingResult }) {
  const applies = rate.applicability === "applicable" && rate.rate_pct !== null;
  return (
    <div className="report-avoid-break rounded border p-3">
      <p className="text-[10px] text-muted-foreground uppercase">{title}</p>
      <p className={applies ? "text-2xl font-semibold text-primary" : "text-sm font-medium"}>
        {applies ? rateText(rate) : rating.status === "unsupported" && rate.applicability === "undetermined"
          ? "Not covered by the supplied grids" : APPLICABILITY_TEXT[rate.applicability] ?? rate.applicability}
      </p>
      {applies && basisText(rate) && <p className="mt-1 text-[10px] text-muted-foreground">{basisText(rate)}</p>}
      {!applies && rate.note && rate.note !== "see candidates" && <p className="mt-1 text-[10px] text-muted-foreground">{readable(rate.note)}</p>}
    </div>
  );
}

function TraceCell({ text, cites }: { text: string; cites: string[] }) {
  return (
    <>
      {text}
      {cites.slice(0, 6).map((c) => <span key={c} className="block text-[10px] text-muted-foreground">{c}</span>)}
      {cites.length > 6 && <span className="block text-[10px] text-muted-foreground">+{cites.length - 6} more citations (in the JSON export)</span>}
    </>
  );
}

type State = { kind: "loading" } | { kind: "error"; message: string } | { kind: "ready"; doc: DocumentDetail; a: AnalysisDetail; version: number };

export function Report() {
  const { documentId, analysisId } = useParams<{ documentId: string; analysisId: string }>();
  const [state, setState] = useState<State>({ kind: "loading" });
  const [generated] = useState(() => new Date());

  useEffect(() => {
    let live = true;
    Promise.all([api.getDocument(documentId), api.getAnalysis(analysisId)]).then(([doc, a]) => {
      if (!live) return;
      const list = [...doc.analyses].reverse().filter((x) => x.is_final || x.id === analysisId);
      const idx = list.findIndex((x) => x.id === analysisId);
      if (idx < 0) return setState({ kind: "error", message: "This analysis does not belong to this document." });
      setState({ kind: "ready", doc, a, version: idx + 1 });
    }, (e) => live && setState({ kind: "error", message: e instanceof ApiError && e.status === 404
      ? "This analysis does not exist or is not available to your account."
      : e instanceof ApiError ? errorText(e) : String(e) }));
    return () => { live = false; };
  }, [documentId, analysisId]);

  if (state.kind === "loading") return <p className="p-8 text-sm text-muted-foreground">Loading report…</p>;
  if (state.kind === "error") {
    return (
      <div className="mx-auto max-w-xl p-8" role="alert">
        <p className="font-medium">The report could not be created</p>
        <p className="mt-1 text-sm text-muted-foreground">{state.message}</p>
        <Link href={`/policies/${documentId}`} className="mt-4 inline-block text-sm text-primary hover:underline">Back to the policy</Link>
      </div>
    );
  }

  const { doc: { document: doc }, a, version } = state;
  const result = a.result as unknown as AnalysisResult;
  const rating = a.is_final ? result.rating : null;   // a withheld rating is never shown
  const why = explainRating(result, a.is_final, a.rating_withheld);
  const ready = ratingReadiness(result, a.is_final);
  const ext = result.extraction;
  const insurer = insurerLabel(rating?.insurer_id) ?? (distinct(getFact(result.facts, "insurer"))[0]?.value as string | undefined) ?? "Not identified";
  const ptype = distinct(getFact(result.facts, "policy_type"));
  const status = rating ? RATING_STATUS[rating.status].label : "Rating withheld";
  const gridCites = rating ? [...rating.od.citations, ...rating.tp.citations].filter((c) => c.kind !== "policy") : [];
  let n = 0;

  return (
    <div className="min-h-svh bg-muted/40 print:bg-white">
      <div className="sticky top-0 z-10 border-b bg-card print:hidden">
        <div className="mx-auto flex max-w-[210mm] flex-wrap items-center gap-2 px-4 py-2.5">
          <Link href={`/policies/${documentId}`} className="inline-flex items-center gap-1 text-sm text-primary hover:underline">
            <ArrowLeft className="size-3.5" aria-hidden /> Back to the policy
          </Link>
          <div className="ml-auto flex flex-wrap gap-2">
            <Button size="sm" variant="outline" onClick={() => downloadJson(buildExport(a, doc, version), exportFilename(doc, version, "json"))}>
              <FileJson aria-hidden /> Download JSON
            </Button>
            <Button size="sm" onClick={() => window.print()}>
              <Printer aria-hidden /> Print / Save as PDF
            </Button>
          </div>
          <p className="flex w-full items-start gap-1.5 text-[11px] text-muted-foreground">
            <ShieldAlert className="mt-px size-3.5 shrink-0" aria-hidden /> {EXPORT_NOTICE} Nothing is uploaded or shared by exporting.
          </p>
        </div>
      </div>

      <article className="mx-auto my-6 max-w-[210mm] bg-white px-[12mm] py-[12mm] text-foreground shadow-sm print:my-0 print:max-w-none print:p-0 print:shadow-none">
        <header className="border-b-2 border-primary pb-3">
          <p className="text-[10px] tracking-widest text-primary uppercase">Vaatun Rater · Motor policy commission analysis</p>
          <h1 className="mt-1 text-xl font-semibold break-words">{doc.filename}</h1>
          <dl className="mt-2 grid grid-cols-2 gap-x-6 gap-y-0.5 text-[11px] sm:grid-cols-3">
            <div><dt className="inline text-muted-foreground">Analysis version: </dt><dd className="inline">v{version} · {SOURCE_TEXT[a.source]}</dd></div>
            <div><dt className="inline text-muted-foreground">Analysed: </dt><dd className="inline">{formatDateTime(a.created_at)}</dd></div>
            <div><dt className="inline text-muted-foreground">Report generated: </dt><dd className="inline">{formatDateTime(generated.toISOString())}</dd></div>
          </dl>
        </header>

        <Section n={++n} title="Summary">
          <div className="grid gap-3 sm:grid-cols-[1fr_1fr]">
            <dl className="grid grid-cols-[8rem_1fr] gap-y-1 text-[11px]">
              <dt className="text-muted-foreground">Insurer</dt><dd>{insurer}</dd>
              <dt className="text-muted-foreground">Policy type</dt><dd>{ptype.length === 1 ? formatValue("enum", ptype[0].value) : "Not determined"}</dd>
              <dt className="text-muted-foreground">Document</dt><dd>{doc.page_count} {doc.page_count === 1 ? "page" : "pages"} · uploaded {formatDateTime(doc.created_at)}{doc.is_sample ? " · challenge sample" : ""}</dd>
              <dt className="text-muted-foreground">Rating status</dt><dd className="font-medium">{status}</dd>
              <dt className="text-muted-foreground">Confidence</dt><dd className="capitalize">{rating ? rating.confidence.level : "—"}</dd>
              <dt className="text-muted-foreground">Next step</dt><dd>{ready.next.map((x) => ({ ready: "Ready for review", clarification: "Clarification required", interpretation: "Grid interpretation required", unsupported: "Unsupported policy", incomplete: "Extraction incomplete" })[x]).join("; ")}</dd>
            </dl>
            {rating ? (
              <div className="grid grid-cols-2 gap-2">
                <RateCell title="Own damage (OD)" rate={rating.od} rating={rating} />
                <RateCell title="Third party (TP)" rate={rating.tp} rating={rating} />
              </div>
            ) : (
              <div className="rounded border border-amber-300 bg-amber-50 p-3 text-[11px] text-amber-900">
                <p className="font-medium">No commission rate is reported</p>
                <p className="mt-1">{a.rating_withheld ?? "The extraction is incomplete, so the rating is withheld."}</p>
              </div>
            )}
          </div>
          {rating?.status === "ambiguous" && (
            <p className="mt-2 text-[11px] text-amber-800">The evidence supports more than one outcome. No rate is reported; possible outcomes are listed under “Possible outcomes” and none of them is a result.</p>
          )}
        </Section>

        <Section n={++n} title={why.tone === "resolved" ? "Why this rate" : why.tone === "ambiguous" ? "Why no single rate" : why.tone === "unsupported" ? "Why no rate" : "Why the rate is withheld"}>
          <p className="text-[11px] font-medium">{why.headline}</p>
          {why.points.length > 0 && (
            <dl className="mt-2 grid grid-cols-[9rem_1fr] gap-x-3 gap-y-1.5 text-[11px]">
              {why.points.map((p, i) => (
                <div key={i} className="contents">
                  <dt className="text-muted-foreground">{p.label}</dt>
                  <dd className="break-words whitespace-pre-line">{p.text}{p.detail && <span className="block text-[10px] text-muted-foreground">{p.detail}</span>}</dd>
                </div>
              ))}
            </dl>
          )}
        </Section>

        <Section n={++n} title="Rating readiness and evidence coverage">
          {ready.counts ? (
            <>
              <p className="text-[11px]">
                Grid inputs available: <b>{ready.counts.available} of {ready.counts.required}</b> · from policy evidence {ready.counts.policy} ·
                derived {ready.counts.derived} · provided by the user {ready.counts.user} · not stated but outcome unaffected {ready.counts.nonBlocking} ·
                blocking {ready.counts.blocking + ready.counts.conflicts + ready.counts.openInterpretations}
              </p>
              <div className="mt-2">
                <Table widths={["30%", "40%", "30%"]} head={["Grid input", "Value", "Status"]} rows={ready.inputs!.map((i) => [
                  i.label,
                  i.value || (i.options > 1 ? `${i.options} possible values checked` : "Not stated"),
                  { policy: "From policy", user: "Provided by the user", derived: "Derived", missing_blocking: "Missing · decides the rate",
                    missing_nonblocking: "Not stated · outcome unaffected", conflict: "Conflicting · decides the rate",
                    interpretation_open: "Grid wording open", interpretation_settled: "Grid wording · outcome unaffected" }[i.category],
                ])} />
              </div>
              <p className="mt-1 text-[10px] text-muted-foreground">Counts describe information availability for the inputs this grid evaluates; they are not extraction accuracy or rating confidence.</p>
            </>
          ) : (
            <p className="text-[11px] text-muted-foreground">This analysis does not record the grid inputs it evaluated, so only the overall readiness is reported.</p>
          )}
        </Section>

        {rating && rating.status === "ambiguous" && rating.candidates.length > 0 && (
          <Section n={++n} title="Possible outcomes (not a result)">
            <Table widths={["44%", "14%", "14%", "28%"]} head={["If", "OD", "TP", "Note"]} rows={rating.candidates.map((c) => {
              const sets = [...new Set(c.assumptions.map((s) => Object.entries(s).map(([k, v]) => `${conditionLabel(k)}: ${String(v).replace(/_/g, " ")}`).join(" · ")))];
              const r = (x: ComponentRate) => c.outcome === "rate" ? rateText(x) : c.outcome === "unsupported" ? "Not covered" : "Undetermined";
              return [sets.slice(0, 4).join("\n") + (sets.length > 4 ? `\n+${sets.length - 4} more` : ""), r(c.od), r(c.tp), readable(c.reason)];
            })} />
          </Section>
        )}

        {result.facts && (
          <Section n={++n} title="Extracted policy facts">
            <Table widths={["24%", "30%", "14%", "32%"]} head={["Fact", "Value", "Source", "Evidence"]} rows={SECTIONS.flatMap((s) => s.fields).map((f) => {
              const fact = getFact(result.facts, f.key);
              const vals = distinct(fact);
              const src = !vals.length ? "Not found" : fact?.source === "user" ? "Provided by the user" : fact?.source === "derived" ? "Derived" : vals.length > 1 ? "Conflicting" : "Policy";
              const ev = vals.flatMap((v) => v.citations).filter((c) => c.kind === "policy").slice(0, 2).map(citeText).join("\n");
              return [f.label, vals.length ? vals.map((v) => formatValue(f.kind, v.value)).join(" / ") : "—", src, ev || (fact?.note ? readable(fact.note) : "—")];
            })} />
          </Section>
        )}

        {gridCites.length > 0 && (
          <Section n={++n} title="Grid citations">
            <Table widths={["34%", "22%", "44%"]} head={["Grid file", "Location", "Cell content"]} rows={gridCites.map((c) => [basename(c.source), cellRef(c), c.quote ? readable(c.quote) : "—"])} />
          </Section>
        )}

        {(rating || ext?.incomplete.length) && (
          <Section n={++n} title="Missing facts, unresolved interpretations and warnings">
            <ul className="list-disc space-y-1 pl-5 text-[11px]">
              {ext?.incomplete.map((x, i) => <li key={`inc${i}`}>Not extracted: {readable(x)}</li>)}
              {rating?.fact_issues.map((f, i) => <li key={`fi${i}`}>{f.kind === "missing" ? "Missing" : f.kind === "conflict" ? "Conflict" : "Invalid"} · {conditionLabel(f.field)}: {readable(f.detail)}</li>)}
              {rating?.unresolved_interpretations.map((u, i) => <li key={`ui${i}`}>Unresolved grid wording: {readable(u)}</li>)}
              {rating?.clarifications.map((q, i) => <li key={`cq${i}`}>Open question: {q}</li>)}
              {rating?.grid_applicability && <li>Grid period ({rating.grid_applicability.status.replace(/_/g, " ")}): {readable(rating.grid_applicability.detail)}</li>}
              {rating?.warnings.map((w, i) => <li key={`w${i}`}>{readable(w)}</li>)}
              {rating?.confidence.explanation.map((e, i) => <li key={`c${i}`}>Confidence note: {readable(e)}</li>)}
            </ul>
          </Section>
        )}

        {a.clarification && (
          <Section n={++n} title="User-provided clarifications">
            <p className="text-[11px]">Answered {formatDateTime(a.clarification.created_at)}. These answers are recorded as facts provided by the user, not as policy evidence.</p>
            <ul className="mt-1 list-disc pl-5 text-[11px]">
              {Object.entries(a.clarification.answers).flatMap(([dim, vals]) => Object.entries(vals).map(([k, v]) => (
                <li key={`${dim}-${k}`}>{conditionLabel(k)}: {Array.isArray(v) ? v.join(", ") || "none" : typeof v === "boolean" ? (v ? "Yes" : "No") : String(v).replace(/_/g, " ")}</li>
              )))}
            </ul>
          </Section>
        )}

        {rating && (
          <Section n={++n} title="Decision trace">
            <Table widths={["6%", "16%", "78%"]} head={["#", "Stage", "Step and evidence"]} rows={[...rating.trace].sort((x, y) => x.order - y.order).map((t) => [
              String(t.order),
              t.stage.replace(/_/g, " "),
              <TraceCell key={t.order} text={readable(t.description)} cites={[...new Set(t.citations.map(citeText))]} />,
            ])} />
          </Section>
        )}

        <Section n={++n} title="Provenance and limitations">
          <dl className="grid grid-cols-[10rem_1fr] gap-y-1 text-[11px]">
            <dt className="text-muted-foreground">Data source</dt><dd>{providerText(ext?.provider, ext?.model)}</dd>
            <dt className="text-muted-foreground">Extraction</dt><dd>{!ext ? "—" : ext.status === "ok" ? "Complete" : `${ext.status.replace(/_/g, " ")}${ext.incomplete.length ? ` (${ext.incomplete.length} part(s) unread)` : ""}`}</dd>
            <dt className="text-muted-foreground">Engine / prompt</dt><dd>{a.engine_version ?? "—"} / {a.prompt_version ?? "—"}</dd>
            {rating?.grid_source && <><dt className="text-muted-foreground">Grid</dt><dd>{basename(rating.grid_source)}</dd></>}
          </dl>
          <ul className="mt-2 list-disc space-y-0.5 pl-5 text-[10px] text-muted-foreground">
            <li>Policy facts were extracted with AI assistance from locally OCR-read, redacted pages and validated against the page text; extraction can still misread values. Verify against the cited pages.</li>
            <li>Commission rates are computed deterministically from the supplied grids; this report restates the stored analysis and recalculates nothing.</li>
            <li>A rate labelled as a maximum is the grid&rsquo;s published upper limit; no premium basis is assumed where the grid does not state one.</li>
            <li>This report covers analysis version v{version} only; later versions may differ.</li>
          </ul>
        </Section>

        <footer className="mt-8 border-t pt-2 text-[9px] text-muted-foreground">
          {doc.filename} · analysis v{version} · generated {formatDateTime(generated.toISOString())} · {EXPORT_NOTICE}{" "}
          Independent recruitment challenge submission; not an official Vaatun product.
        </footer>
      </article>
    </div>
  );
}
