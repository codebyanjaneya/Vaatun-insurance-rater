-- Reprocessing a completed document. Retry re-runs a failed/partial job; Reprocess runs the current
-- pipeline again on the stored PDF of a COMPLETED document and, only on success, adds a new linked analysis version.
-- Earlier analyses, evidence and clarification versions are never modified.
alter table public.jobs add column kind text not null default 'extract' check (kind in ('extract', 'reprocess'));
-- the analysis that was current when the reprocess was requested (the version the new result follows)
alter table public.jobs add column reprocess_of uuid references public.analyses (id) on delete set null;
alter table public.jobs add constraint jobs_reprocess_has_base check (kind = 'reprocess' or reprocess_of is null);

alter table public.analyses drop constraint analyses_source_check;
alter table public.analyses add constraint analyses_source_check
    check (source in ('extraction', 'clarification', 'reprocess'));
alter table public.analyses add column reprocess_of uuid references public.analyses (id) on delete set null;
alter table public.analyses add constraint analyses_reprocess_has_job check (source <> 'reprocess' or job_id is not null);
