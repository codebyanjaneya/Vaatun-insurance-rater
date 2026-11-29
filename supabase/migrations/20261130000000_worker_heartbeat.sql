-- Worker heartbeat: lets the API tell reviewers whether a processing worker is currently online, without exposing
-- anything about the machine. Additive and backward-compatible: older workers simply never write here.
create table public.worker_heartbeats (
    worker_id   text primary key,               -- random per process (no hostname, PID or address)
    state       text not null check (state in ('idle', 'busy')),
    started_at  timestamptz not null default now(),
    last_seen   timestamptz not null default now()
);

create index worker_heartbeats_last_seen on public.worker_heartbeats (last_seen desc);

-- worker/API (service role) only: RLS on, no policy, no client privileges
alter table public.worker_heartbeats enable row level security;
revoke all on public.worker_heartbeats from anon, authenticated;
