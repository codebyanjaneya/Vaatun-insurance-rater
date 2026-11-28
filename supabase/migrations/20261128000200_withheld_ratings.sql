-- An incomplete extraction must never expose commission rates to a client, by any route (API parameter,
-- PostgREST, supabase-js). analyses.result keeps rating = null for non-final analyses; the provisional rating is
-- kept for audit in a table no client role can read.
create table public.withheld_ratings (
    analysis_id uuid primary key references public.analyses (id) on delete cascade,
    reason      text not null,
    rating      jsonb not null,
    created_at  timestamptz not null default now()
);
alter table public.withheld_ratings enable row level security;          -- no policy: deny all clients
revoke all on public.withheld_ratings from anon, authenticated;

-- a non-final analysis may not carry a rating in its client-readable result
alter table public.analyses add constraint analyses_no_rating_unless_final
    check (is_final or result -> 'rating' is null or jsonb_typeof(result -> 'rating') = 'null');

-- trigger function: never callable by clients
revoke execute on function public.handle_new_user() from public, anon, authenticated;
