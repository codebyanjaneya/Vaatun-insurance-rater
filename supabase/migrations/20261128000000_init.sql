-- Vaatun rater backend schema. Supabase Postgres: auth.users, auth.uid(), roles anon/authenticated
-- and the storage schema are provided by the platform.
--
-- Access model: clients never write. The backend writes with the table-owner connection and reads on behalf
-- of a user with `SET LOCAL ROLE authenticated` + JWT claims, so RLS below also guards the backend's own reads.

create type public.job_status as enum ('queued', 'processing', 'completed', 'partial', 'quota_blocked', 'failed');

-- ------------------------------------------------------------------ profiles (invite-only gate)
create table public.profiles (
    user_id                     uuid primary key references auth.users (id) on delete cascade,
    email                       text,
    -- invite-only, enforced server-side too: an operator sets approved = true for invited reviewers
    approved                    boolean not null default false,
    -- server-side authorization to send this user's NON-sample uploads (redacted) to the external extractor.
    -- Operator-only; never set from a client; useless unless the server flag is on as well.
    external_processing_allowed boolean not null default false,
    created_at                  timestamptz not null default now()
);

create function public.handle_new_user() returns trigger
    language plpgsql security definer set search_path = '' as
$$
begin
    insert into public.profiles (user_id, email) values (new.id, new.email) on conflict do nothing;
    return new;
end;
$$;

create trigger on_auth_user_created
    after insert on auth.users for each row execute function public.handle_new_user();

-- ------------------------------------------------------------------ consent records
create table public.upload_consents (
    id              uuid primary key default gen_random_uuid(),
    owner_id        uuid not null references auth.users (id) on delete cascade,
    consent_version text not null,
    text_sha256     text not null check (text_sha256 ~ '^[0-9a-f]{64}$'),   -- exact wording shown
    statements      jsonb not null,                                           -- what was affirmed
    accepted_at     timestamptz not null default now()
);
create index upload_consents_owner on public.upload_consents (owner_id, accepted_at desc);

-- ------------------------------------------------------------------ documents (uploaded PDFs)
create table public.documents (
    id           uuid primary key default gen_random_uuid(),
    owner_id     uuid not null references auth.users (id) on delete cascade,
    filename     text not null check (length(filename) between 1 and 255),
    sha256       text not null check (sha256 ~ '^[0-9a-f]{64}$'),
    size_bytes   integer not null check (size_bytes > 0),
    page_count   integer not null check (page_count > 0),
    storage_path text not null unique,
    is_sample    boolean not null default false,          -- one of the challenge's synthetic sample policies
    consent_id   uuid not null references public.upload_consents (id),
    created_at   timestamptz not null default now()
);
create unique index documents_owner_sha256 on public.documents (owner_id, sha256);     -- duplicate uploads
create index documents_owner_created on public.documents (owner_id, created_at desc, id desc);

-- ------------------------------------------------------------------ jobs (durable queue)
create table public.jobs (
    id               uuid primary key default gen_random_uuid(),
    document_id      uuid not null references public.documents (id) on delete cascade,
    owner_id         uuid not null references auth.users (id) on delete cascade,
    status           public.job_status not null default 'queued',
    stage            text,
    progress         jsonb not null default '{}',
    attempts         integer not null default 0,
    max_attempts     integer not null default 3,
    next_attempt_at  timestamptz not null default now(),
    lease_owner      text,
    lease_expires_at timestamptz,
    error_code       text,
    error_message    text,
    resume_at        timestamptz,                         -- quota_blocked: provider-stated reset
    created_at       timestamptz not null default now(),
    started_at       timestamptz,
    finished_at      timestamptz,
    updated_at       timestamptz not null default now()
);
create unique index jobs_one_active_per_document on public.jobs (document_id)
    where status in ('queued', 'processing', 'quota_blocked');
create index jobs_due on public.jobs (next_attempt_at) where status in ('queued', 'quota_blocked');
create index jobs_lease on public.jobs (lease_expires_at) where status = 'processing';
create index jobs_owner_created on public.jobs (owner_id, created_at desc);
create index jobs_document on public.jobs (document_id, created_at desc);

-- ------------------------------------------------------------------ extraction checkpoints
-- One finished extraction task (model JSON from REDACTED pages, or a "split" marker). Never OCR text or images.
create table public.extraction_checkpoints (
    document_id uuid not null references public.documents (id) on delete cascade,
    key         text not null,
    payload     text not null,
    created_at  timestamptz not null default now(),
    primary key (document_id, key)
);

-- ------------------------------------------------------------------ analyses (results)
create table public.analyses (
    id                 uuid primary key default gen_random_uuid(),
    job_id             uuid not null unique references public.jobs (id) on delete cascade,
    document_id        uuid not null references public.documents (id) on delete cascade,
    owner_id           uuid not null references auth.users (id) on delete cascade,
    outcome            text not null check (outcome in ('rated', 'not_a_policy', 'invalid_document')),
    -- false = incomplete extraction: never shown as a rating; summary rate columns stay NULL
    is_final           boolean not null,
    rating_status      text,
    confidence         text,
    insurer_id         text,
    od_rate            numeric,
    tp_rate            numeric,
    od_applicability   text,
    tp_applicability   text,
    result             jsonb not null,                    -- the complete AnalysisResult, verbatim
    engine_version     text,
    prompt_version     text,
    model              text,
    grid_bundle_sha256 text,
    created_at         timestamptz not null default now(),
    check (is_final or (od_rate is null and tp_rate is null))
);
create index analyses_document on public.analyses (document_id, created_at desc);
create index analyses_owner on public.analyses (owner_id, created_at desc);

-- ------------------------------------------------------------------ worker-only tables
create table public.provider_quota (
    provider      text primary key,
    blocked_until timestamptz not null,
    reason        text,
    updated_at    timestamptz not null default now()
);

create table public.storage_orphans (                    -- objects whose DB rows are gone: swept by the worker
    path       text primary key,
    reason     text not null,
    created_at timestamptz not null default now()
);

-- ------------------------------------------------------------------ row-level security
alter table public.profiles enable row level security;
alter table public.upload_consents enable row level security;
alter table public.documents enable row level security;
alter table public.jobs enable row level security;
alter table public.extraction_checkpoints enable row level security;
alter table public.analyses enable row level security;
alter table public.provider_quota enable row level security;
alter table public.storage_orphans enable row level security;

-- clients may read their own rows only; no client writes at all; worker-only tables have no policy (deny)
revoke all on public.profiles, public.upload_consents, public.documents, public.jobs, public.extraction_checkpoints,
    public.analyses, public.provider_quota, public.storage_orphans from anon, authenticated;
grant select on public.profiles, public.upload_consents, public.documents, public.jobs, public.analyses
    to authenticated;

create policy profiles_own on public.profiles for select to authenticated using (user_id = (select auth.uid()));
create policy consents_own on public.upload_consents for select to authenticated using (owner_id = (select auth.uid()));
create policy documents_own on public.documents for select to authenticated using (owner_id = (select auth.uid()));
create policy jobs_own on public.jobs for select to authenticated using (owner_id = (select auth.uid()));
create policy analyses_own on public.analyses for select to authenticated using (owner_id = (select auth.uid()));
