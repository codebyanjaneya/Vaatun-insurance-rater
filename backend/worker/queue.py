"""Postgres job queue: claim with FOR UPDATE SKIP LOCKED, leases renewed by a heartbeat, fenced finishes.

Attempts count real tries only: a claim from 'queued' or a re-claim after a lost lease (crashed worker) counts;
resuming a quota_blocked job does not (waiting for a provider reset is not a failure).
"""
from __future__ import annotations

import json


def claim(cur, worker_id: str, lease_s: int):
    cur.execute("""
        update public.jobs j set
            attempts = j.attempts + case when j.status = 'quota_blocked' then 0 else 1 end,
            status = 'processing', lease_owner = %(w)s, lease_expires_at = now() + make_interval(secs => %(l)s),
            started_at = coalesce(j.started_at, now()), updated_at = now(), stage = 'claimed'
        where j.id = (
            select id from public.jobs
            where (status in ('queued', 'quota_blocked') and next_attempt_at <= now())
               or (status = 'processing' and lease_expires_at < now())
            order by next_attempt_at, created_at
            for update skip locked limit 1)
        returning j.*""", {"w": worker_id, "l": lease_s})
    return cur.fetchone()


def renew(cur, job_id, worker_id: str, lease_s: int) -> bool:
    cur.execute("update public.jobs set lease_expires_at = now() + make_interval(secs => %s), updated_at = now() "
                "where id = %s and lease_owner = %s and status = 'processing'", (lease_s, job_id, worker_id))
    return cur.rowcount == 1


def progress(cur, job_id, worker_id: str, stage: str, data: dict) -> bool:
    cur.execute("update public.jobs set stage = %s, progress = %s::jsonb, updated_at = now() "
                "where id = %s and lease_owner = %s and status = 'processing'",
                (stage, json.dumps(data), job_id, worker_id))
    return cur.rowcount == 1


def finish(cur, job_id, worker_id: str, status: str, *, error_code=None, error_message=None, resume_at=None,
           next_attempt_at=None) -> bool:
    """Fenced: only the lease holder can finish; False means the job was taken over or deleted meanwhile."""
    terminal = status in ("completed", "partial", "failed")
    cur.execute("""
        update public.jobs set status = %(s)s, error_code = %(c)s, error_message = %(m)s, resume_at = %(r)s,
            next_attempt_at = coalesce(%(n)s, next_attempt_at), lease_owner = null, lease_expires_at = null,
            finished_at = case when %(t)s then now() else null end, updated_at = now(),
            stage = case when %(t)s then 'done' else stage end
        where id = %(id)s and lease_owner = %(w)s and status = 'processing'""",
                {"s": status, "c": error_code, "m": error_message and error_message[:1000], "r": resume_at,
                 "n": next_attempt_at, "t": terminal, "id": job_id, "w": worker_id})
    return cur.rowcount == 1


def provider_blocked_until(cur, provider: str):
    cur.execute("select blocked_until from public.provider_quota where provider = %s and blocked_until > now()",
                (provider,))
    row = cur.fetchone()
    return row and row["blocked_until"]


def block_provider(cur, provider: str, until, reason: str):
    cur.execute("""insert into public.provider_quota (provider, blocked_until, reason) values (%s, %s, %s)
                   on conflict (provider) do update set blocked_until = greatest(excluded.blocked_until,
                   public.provider_quota.blocked_until), reason = excluded.reason, updated_at = now()""",
                (provider, until, reason[:300]))
