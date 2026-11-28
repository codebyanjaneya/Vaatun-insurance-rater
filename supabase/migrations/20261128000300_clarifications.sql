-- Clarification answers and deterministic re-rating.
-- A clarified analysis is a NEW row linked to the analysis it answers (history is never overwritten). It has no job
-- (no extraction ran), so job_id becomes nullable; source says how the row was produced.
alter table public.analyses alter column job_id drop not null;
alter table public.analyses add column source text not null default 'extraction'
    check (source in ('extraction', 'clarification'));
alter table public.analyses add column parent_analysis_id uuid references public.analyses (id) on delete cascade;
alter table public.analyses add constraint analyses_clarification_has_parent
    check ((source = 'clarification') = (parent_analysis_id is not null and job_id is null));
-- one clarification per analysis: duplicate or concurrent submissions against the same analysis cannot fork history
create unique index analyses_one_clarification_per_parent on public.analyses (parent_analysis_id)
    where parent_analysis_id is not null;

-- what the user answered, verbatim and validated, with the questions it answered (provenance)
create table public.clarifications (
    id                 uuid primary key default gen_random_uuid(),
    analysis_id        uuid not null unique references public.analyses (id) on delete cascade,  -- the new analysis
    parent_analysis_id uuid not null references public.analyses (id) on delete cascade,
    document_id        uuid not null references public.documents (id) on delete cascade,
    owner_id           uuid not null references auth.users (id) on delete cascade,
    questions          jsonb not null,
    answers            jsonb not null,
    created_at         timestamptz not null default now()
);
create index clarifications_document on public.clarifications (document_id, created_at desc);

alter table public.clarifications enable row level security;
revoke all on public.clarifications from anon, authenticated;
grant select on public.clarifications to authenticated;
create policy clarifications_own on public.clarifications for select to authenticated
    using (owner_id = (select auth.uid()));
