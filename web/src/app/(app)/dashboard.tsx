"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowRight, CircleCheck, Clock, FileStack, FlaskConical, TriangleAlert, type LucideIcon } from "lucide-react";

import { CountUp } from "@/components/count-up";
import { EmptyState, ErrorState, MockModeBadge, PolicyTable, TableSkeleton, UploadButton } from "@/components/policy-ui";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api/client";
import type { DocumentListItem, JobStatus, Me, RatingStatus } from "@/lib/api/types";
import { effectiveStatus } from "@/lib/doc-status";
import { JOB_STATUS, RATING_STATUS, firstName } from "@/lib/format";
import { errorText, useDocuments } from "@/lib/use-documents";

const IN_PROGRESS: JobStatus[] = ["queued", "processing", "quota_blocked"];
const ATTENTION: JobStatus[] = ["failed", "partial"];

/** Needs a person: processing failed or stayed incomplete, or the final rating is ambiguous (clarification or review
 * needed). Unsupported is a definitive "not covered" answer and is not counted. Each policy counts once. */
function needsAttention(d: DocumentListItem) {
  const st = effectiveStatus(d.latest_job, d.analysis);   // a failed reprocess with an analysis is not "failed"
  return (!!st && ATTENTION.includes(st)) ||
    (!!d.analysis?.is_final && d.analysis.rating_status === "ambiguous");
}

function count(items: DocumentListItem[], pred: (d: DocumentListItem) => boolean) {
  return items.reduce((n, d) => n + (pred(d) ? 1 : 0), 0);
}

/** Each bar is the row's share of `total` (the relevant population), not of the largest row. */
function Bars({ rows, total, empty, caption }: { rows: { label: string; value: number }[]; total: number; empty: string; caption: string }) {
  if (total === 0) return <p className="py-8 text-center text-xs text-muted-foreground">{empty}</p>;
  return (
    <>
      <ul className="grid gap-3.5">
        {rows.map((r) => {
          const pct = Math.round((r.value / total) * 100);
          return (
            <li key={r.label} className="grid grid-cols-[8.5rem_1fr_4.5rem] items-center gap-3 text-sm">
              <span className="truncate text-foreground">{r.label}</span>
              <span className="h-1.5 rounded-full bg-muted" aria-hidden>
                <span className="block h-full rounded-full bg-primary transition-[width] duration-500 ease-out motion-reduce:transition-none" style={{ width: `${(r.value / total) * 100}%` }} />
              </span>
              <span className="text-right text-xs text-muted-foreground tabular-nums">
                {r.value} · {pct}%
              </span>
            </li>
          );
        })}
      </ul>
      <p className="mt-4 text-[11px] text-muted-foreground">{caption}</p>
    </>
  );
}

function Panel({ title, children, action }: { title: string; children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <section className="rounded-md border bg-card animate-in fade-in slide-in-from-bottom-1 duration-300">
      <div className="flex items-center justify-between px-5 pt-5 pb-4">
        <h2 className="text-[15px] font-medium">{title}</h2>
        {action}
      </div>
      <div className="px-5 pb-5">{children}</div>
    </section>
  );
}

function Metric({ icon: Icon, label, value }: { icon: LucideIcon; label: string; value: React.ReactNode }) {
  return (
    <div className="flex items-start gap-4 border-b border-white/15 py-5 last:border-b-0">
      <Icon className="mt-0.5 size-5 shrink-0 opacity-80" aria-hidden />
      <div>
        <p className="text-xs opacity-80">{label}</p>
        <p className="mt-1 text-2xl font-light tabular-nums">{value}</p>
      </div>
    </div>
  );
}

export function Dashboard() {
  const { state, reload } = useDocuments();
  const [me, setMe] = useState<Me | null>(null);

  useEffect(() => {
    api.me().then(setMe, () => setMe(null));          // greeting/account panel only; errors surface via the list
  }, []);

  const items = state.kind === "ready" ? state.items : [];
  const ready = state.kind === "ready";
  const fmt = (n: number) => (ready ? String(n).padStart(2, "0") : "—");

  const statusRows = (Object.keys(JOB_STATUS) as JobStatus[]).map((s) => ({
    label: JOB_STATUS[s].label,
    value: count(items, (d) => effectiveStatus(d.latest_job, d.analysis) === s),
  }));
  const ratingRows = [
    ...(Object.keys(RATING_STATUS) as RatingStatus[]).map((s) => ({
      label: RATING_STATUS[s].label,
      value: count(items, (d) => !!d.analysis?.is_final && d.analysis.rating_status === s),
    })),
    { label: "Not a policy", value: count(items, (d) => d.analysis?.outcome === "not_a_policy") },
    { label: "Withheld", value: count(items, (d) => d.analysis?.is_final === false) },
  ];

  return (
    <div className="flex min-h-svh flex-col xl:flex-row">
      <div className="min-w-0 flex-1 px-5 py-8 md:px-10">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">Hello, {me ? firstName(me.email) : "there"}!</h1>
            <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
              Welcome back to the commission rater portal
              <MockModeBadge mode={me?.extraction_mode} />
            </p>
          </div>
          <UploadButton />
        </div>

        <div className="mt-8 grid gap-6 lg:grid-cols-2">
          <Panel title="Processing status">
            {state.kind === "loading" ? (
              <Skeleton className="h-36" />
            ) : (
              <Bars rows={statusRows} total={count(items, (d) => !!d.latest_job)} empty="No policies uploaded yet."
                caption="Share of uploaded policies by the status of their latest processing job." />
            )}
          </Panel>
          <Panel title="Rating outcomes">
            {state.kind === "loading" ? (
              <Skeleton className="h-36" />
            ) : (
              <Bars rows={ratingRows} total={ratingRows.reduce((n, r) => n + r.value, 0)} empty="No analyses completed yet."
                caption="Share of analysed policies by their current result (withheld = extraction incomplete)." />
            )}
          </Panel>
        </div>

        <section className="mt-10 animate-in fade-in slide-in-from-bottom-1 duration-300 delay-75 fill-mode-both">
          <div className="mb-3 flex items-center gap-4">
            <h2 className="text-[15px] font-medium">Recent policies</h2>
            <Link href="/history" className="inline-flex items-center gap-1 text-sm text-primary hover:underline">
              View all <ArrowRight className="size-3.5" aria-hidden />
            </Link>
          </div>
          <div className="rounded-md border bg-card">
            {state.kind === "loading" && <TableSkeleton rows={4} />}
            {state.kind === "error" && <ErrorState message={errorText(state.error)} onRetry={reload} />}
            {ready && items.length === 0 && (
              <EmptyState
                title="No policies uploaded yet"
                text="Upload a motor policy PDF to extract its facts and resolve the commission rates from the insurer grids."
                action={<UploadButton />}
              />
            )}
            {ready && items.length > 0 && <PolicyTable items={items.slice(0, 6)} />}
          </div>
        </section>
      </div>

      <aside className="bg-primary px-7 py-8 text-primary-foreground xl:sticky xl:top-0 xl:h-svh xl:w-80 xl:shrink-0">
        <h2 className="text-[15px] font-medium">Overview</h2>
        <div className="mt-2">
          <Metric icon={FileStack} label="Policies uploaded" value={<CountUp value={items.length} format={fmt} />} />
          <Metric icon={CircleCheck} label="Completed analyses (from the policy PDF)"
            value={<CountUp value={count(items, (d) => !!d.analysis?.is_final && d.analysis.extraction_provider !== "mock")} format={fmt} />} />
          {count(items, (d) => d.analysis?.extraction_provider === "mock") > 0 && (
            <Metric icon={FlaskConical} label="Test-data analyses (mock, not counted above)"
              value={<CountUp value={count(items, (d) => d.analysis?.extraction_provider === "mock")} format={fmt} />} />
          )}
          <Metric
            icon={Clock}
            label="In progress"
            value={<CountUp value={count(items, (d) => !!d.latest_job && IN_PROGRESS.includes(d.latest_job.status))} format={fmt} />}
          />
          <Metric icon={TriangleAlert} label="Need attention (failed, incomplete or ambiguous)" value={<CountUp value={count(items, needsAttention)} format={fmt} />} />
        </div>
        {state.kind === "ready" && state.truncated && (
          <p className="mt-2 text-xs opacity-75">Counts cover your latest 1,000 policies.</p>
        )}

        <h2 className="mt-8 text-[15px] font-medium">Account</h2>
        <ul className="mt-3 divide-y divide-white/15 text-sm">
          <li className="py-3">
            <p className="text-xs opacity-75">Access</p>
            <p>{me ? (me.approved ? "Approved reviewer" : "Not approved") : "—"}</p>
          </li>
          <li className="py-3">
            <p className="text-xs opacity-75">Processing of your own (non-sample) PDFs</p>
            <p>{me ? (me.external_processing ? "Enabled" : "Not enabled for this account (sample policies only)") : "—"}</p>
          </li>
          <li className="py-3">
            <p className="text-xs opacity-75">Upload limits</p>
            <p>
              {me
                ? `${Math.round(me.limits.max_upload_bytes / 1048576)} MB · ${me.limits.max_pages} pages · ${me.limits.max_uploads_per_day}/day`
                : "—"}
            </p>
          </li>
        </ul>
      </aside>
    </div>
  );
}
