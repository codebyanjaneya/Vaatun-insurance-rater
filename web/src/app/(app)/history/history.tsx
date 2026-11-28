"use client";

import { useEffect, useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Search } from "lucide-react";

import { EmptyState, ErrorState, MockModeBadge, PolicyTable, TableSkeleton, UploadButton } from "@/components/policy-ui";
import { api } from "@/lib/api/client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { DocumentListItem, JobStatus } from "@/lib/api/types";
import { effectiveStatus } from "@/lib/doc-status";
import { JOB_STATUS, insurerLabel } from "@/lib/format";
import { cn } from "@/lib/utils";
import { errorText, useDocuments } from "@/lib/use-documents";

const PAGE_SIZE = 15;
type Filter = "all" | JobStatus;
const FILTERS: Filter[] = ["all", "completed", "processing", "queued", "quota_blocked", "partial", "failed"];

function matches(d: DocumentListItem, q: string) {
  if (!q) return true;
  const hay = `${d.filename} ${insurerLabel(d.analysis?.insurer_id) ?? ""}`.toLowerCase();
  return hay.includes(q);
}

export function History() {
  const { state, reload } = useDocuments();
  const [mode, setMode] = useState<"mock" | "replay" | "live" | undefined>();
  useEffect(() => {
    api.me().then((m) => setMode(m.extraction_mode), () => setMode(undefined));
  }, []);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [page, setPage] = useState(0);

  const all = useMemo(() => (state.kind === "ready" ? state.items : []), [state]);
  const counts = useMemo(() => {
    const c: Record<string, number> = { all: all.length };
    for (const d of all) {
      const st = effectiveStatus(d.latest_job, d.analysis);
      if (st) c[st] = (c[st] ?? 0) + 1;
    }
    return c;
  }, [all]);
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return all.filter((d) => (filter === "all" || effectiveStatus(d.latest_job, d.analysis) === filter) && matches(d, q));
  }, [all, query, filter]);

  const pages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const current = Math.min(page, pages - 1);
  const rows = filtered.slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE);

  return (
    <div className="px-5 py-8 md:px-10">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Policy history</h1>
          <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
            Every policy you uploaded, with its processing status and rating.
            <MockModeBadge mode={mode} />
          </p>
        </div>
        <UploadButton />
      </div>

      <div className="mt-8 flex flex-col gap-4 lg:flex-row lg:items-center">
        <div className="relative lg:w-80">
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
          <Input
            type="search"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setPage(0);
            }}
            placeholder="Search by file name or insurer"
            aria-label="Search policies"
            className="bg-card pl-9"
          />
        </div>
        <div role="group" aria-label="Filter by status" className="flex flex-wrap gap-1.5">
          {FILTERS.map((f) => (
            <button
              key={f}
              type="button"
              aria-pressed={filter === f}
              onClick={() => {
                setFilter(f);
                setPage(0);
              }}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-xs transition-colors",
                filter === f
                  ? "border-primary bg-primary text-primary-foreground"
                  : "bg-card text-foreground hover:border-primary/40",
              )}
            >
              {f === "all" ? "All" : JOB_STATUS[f].label}
              {state.kind === "ready" && <span className="tabular-nums opacity-70">{counts[f] ?? 0}</span>}
            </button>
          ))}
        </div>
      </div>

      <div className="mt-4 rounded-md border bg-card">
        {state.kind === "loading" && <TableSkeleton rows={8} />}
        {state.kind === "error" && <ErrorState message={errorText(state.error)} onRetry={reload} />}
        {state.kind === "ready" && all.length === 0 && (
          <EmptyState
            title="No policies uploaded yet"
            text="Policies you upload will be listed here with their processing status and commission rating."
            action={<UploadButton />}
          />
        )}
        {state.kind === "ready" && all.length > 0 && filtered.length === 0 && (
          <EmptyState title="No matching policies" text="Try a different search term or status filter." />
        )}
        {rows.length > 0 && <PolicyTable items={rows} />}
      </div>

      {state.kind === "ready" && filtered.length > 0 && (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 text-sm text-muted-foreground">
          <p className="tabular-nums">
            Showing {current * PAGE_SIZE + 1}–{Math.min((current + 1) * PAGE_SIZE, filtered.length)} of {filtered.length}
            {state.truncated && " (latest 1,000 policies loaded)"}
          </p>
          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" disabled={current === 0} onClick={() => setPage(current - 1)}>
              <ChevronLeft aria-hidden />
              Previous
            </Button>
            <span className="tabular-nums">
              Page {current + 1} of {pages}
            </span>
            <Button variant="outline" size="sm" disabled={current >= pages - 1} onClick={() => setPage(current + 1)}>
              Next
              <ChevronRight aria-hidden />
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
