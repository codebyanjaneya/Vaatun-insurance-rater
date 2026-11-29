"use client";

import Link from "next/link";
import { AlertCircle, FileText, Plus, RefreshCw } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import type { DocumentListItem } from "@/lib/api/types";
import { statusBadge } from "@/lib/doc-status";
import { JOB_STATUS, RATING_STATUS, formatDate, insurerLabel, ratingView, type Tone } from "@/lib/format";
import { cn } from "@/lib/utils";

const TONE: Record<Tone, string> = {
  neutral: "bg-muted text-muted-foreground",
  info: "bg-accent text-accent-foreground",
  success: "bg-emerald-50 text-emerald-700",
  warning: "bg-amber-50 text-amber-700",
  danger: "bg-red-50 text-red-700",
};

export function StatusPill({ label, tone }: { label: string; tone: Tone }) {
  return (
    <span className={cn("inline-flex items-center rounded px-2 py-0.5 text-xs font-medium whitespace-nowrap", TONE[tone])}>
      {label}
    </span>
  );
}

export function RatingCell({ item }: { item: DocumentListItem }) {
  const v = ratingView(item.analysis);
  if (v.kind === "withheld") {
    return <span className="text-xs text-muted-foreground">Withheld · extraction incomplete</span>;
  }
  if (v.kind === "refusal") return <span className="text-xs text-muted-foreground">{v.label}</span>;
  if (v.kind === "none") return <span className="text-xs text-muted-foreground">—</span>;
  const s = RATING_STATUS[v.status];
  return (
    <div className="grid justify-items-start gap-1">
      <StatusPill label={s.label} tone={s.tone} />
      <span className="grid text-xs leading-5 whitespace-nowrap tabular-nums text-foreground">
        <span>OD {v.od}</span>
        <span>TP {v.tp}</span>
      </span>
    </div>
  );
}

const HEAD = "px-3 py-2.5 text-left text-[11px] font-medium tracking-wide text-muted-foreground uppercase";

/** Policy history table. Each row links to the (planned) analysis details route. */
export function PolicyTable({ items }: { items: DocumentListItem[] }) {
  return (
    <>
    <ul className="divide-y sm:hidden">
      {items.map((d) => {
        const job = statusBadge(d.latest_job, d.analysis, JOB_STATUS);
        return (
          <li key={d.id}>
            <Link href={`/policies/${d.id}`} className="grid gap-2 px-4 py-3 transition-colors duration-150 hover:bg-muted/50">
              <span className="flex items-start gap-2 font-medium text-primary">
                <FileText className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
                <span className="min-w-0 [overflow-wrap:anywhere]">{d.filename}</span>
              </span>
              <span className="flex flex-wrap items-center gap-x-3 gap-y-1 pl-6 text-xs text-muted-foreground">
                <span>{insurerLabel(d.analysis?.insurer_id) ?? "Insurer not identified"}</span>
                <span className="tabular-nums">{formatDate(d.created_at)}</span>
                {job && <StatusPill {...job} />}
              </span>
              <span className="pl-6"><RatingCell item={d} /></span>
            </Link>
          </li>
        );
      })}
    </ul>
    <div className="hidden overflow-x-auto sm:block">
      <table className="w-full min-w-[620px] border-collapse text-sm">
        <thead>
          <tr className="border-b">
            <th className={HEAD}>Policy</th>
            <th className={HEAD}>Insurer</th>
            <th className={HEAD}>Uploaded</th>
            <th className={HEAD}>Status</th>
            <th className={HEAD}>Commission rating</th>
          </tr>
        </thead>
        <tbody>
          {items.map((d) => {
            const job = statusBadge(d.latest_job, d.analysis, JOB_STATUS);
            const href = `/policies/${d.id}`;
            return (
              <tr key={d.id} className="group border-b transition-colors duration-150 last:border-b-0 hover:bg-muted/50">
                <td className="px-3 py-3">
                  <Link href={href} className="flex min-w-0 items-start gap-2.5 font-medium text-primary hover:underline">
                    <FileText className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
                    <span className="min-w-0 [overflow-wrap:anywhere]">{d.filename}</span>
                  </Link>
                  <p className="pl-6.5 text-xs text-muted-foreground">
                    {d.page_count} {d.page_count === 1 ? "page" : "pages"}
                    {d.is_sample ? " · sample policy" : ""}
                  </p>
                </td>
                <td className="px-3 py-3 whitespace-nowrap text-foreground">
                  {insurerLabel(d.analysis?.insurer_id) ?? <span className="text-muted-foreground">—</span>}
                  {d.analysis?.insurer_id && d.analysis.insurer_source === "user" && (
                    <p className="text-[11px] text-muted-foreground">provided by you</p>
                  )}
                  {d.analysis?.extraction_provider === "mock" && (
                    <p className="text-[11px] text-amber-700">test data (mock)</p>
                  )}
                  {d.analysis?.extraction_provider === "groq-replay" && (
                    <p className="text-[11px] text-sky-700">saved extraction (replay)</p>
                  )}
                </td>
                <td className="px-3 py-3 whitespace-nowrap text-foreground tabular-nums">{formatDate(d.created_at)}</td>
                <td className="px-3 py-3">{job ? <StatusPill {...job} /> : <span className="text-muted-foreground">—</span>}</td>
                <td className="px-3 py-3">
                  <RatingCell item={d} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
    </>
  );
}

export function TableSkeleton({ rows = 5 }: { rows?: number }) {
  return (
    <div className="grid gap-px" aria-busy="true" aria-label="Loading policies">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex items-center gap-4 border-b px-4 py-3.5 last:border-b-0">
          <Skeleton className="h-4 w-56" />
          <Skeleton className="h-4 w-24" />
          <Skeleton className="h-4 w-20" />
          <Skeleton className="h-5 w-20" />
          <Skeleton className="ml-auto h-4 w-32" />
        </div>
      ))}
    </div>
  );
}

export function EmptyState({ title, text, action }: { title: string; text: string; action?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 px-6 py-14 text-center">
      <FileText className="size-8 text-muted-foreground/70" aria-hidden />
      <p className="text-sm font-medium">{title}</p>
      <p className="max-w-sm text-xs text-muted-foreground">{text}</p>
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="flex flex-col items-center gap-3 px-6 py-12 text-center" role="alert">
      <AlertCircle className="size-7 text-destructive" aria-hidden />
      <p className="text-sm font-medium">Could not load policies</p>
      <p className="max-w-md text-xs text-muted-foreground">{message}</p>
      <Button variant="outline" size="sm" onClick={onRetry}>
        <RefreshCw aria-hidden />
        Try again
      </Button>
    </div>
  );
}

/** Subtle marker shown while the backend runs the local mock extraction provider. */
export function MockModeBadge({ mode }: { mode?: "mock" | "replay" | "live" }) {
  if (mode === "replay") {
    return (
      <span className="inline-flex items-center rounded border border-sky-300 bg-sky-50 px-2 py-0.5 text-[11px] text-sky-800"
        title="The worker replays saved results of real AI extraction runs; no new extraction requests are made.">
        Local replay mode · saved real extraction
      </span>
    );
  }
  if (mode !== "mock") return null;
  return (
    <span className="inline-flex items-center rounded border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] text-amber-800"
      title="The worker uses the local mock provider: no AI extraction is performed; results are test data.">
      Local test mode · mock extraction
    </span>
  );
}

export function UploadButton({ className }: { className?: string }) {
  return (
    <Link
      href="/upload"
      className={cn(
        "inline-flex h-9 items-center gap-2 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground shadow-xs transition-colors hover:bg-primary/90 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
        className,
      )}
    >
      <Plus className="size-4" aria-hidden />
      Upload policy
    </Link>
  );
}
