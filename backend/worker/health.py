"""Worker heartbeat (public.worker_heartbeats) and the minimal status the API may show reviewers.

A worker writes a beat every HEARTBEAT_S seconds while it runs; it counts as online for FRESH_S seconds after its
last beat. Nothing about the machine is stored or returned: only state and timestamps.
"""
from __future__ import annotations

HEARTBEAT_S = 20
FRESH_S = 75            # > 3 missed beats: temporarily unavailable
FORGET_S = 7 * 86400    # rows older than this are pruned; with none left the status is "unknown"


def beat(cur, worker_id: str, state: str) -> None:
    cur.execute("""
        insert into public.worker_heartbeats (worker_id, state) values (%s, %s)
        on conflict (worker_id) do update set state = excluded.state, last_seen = now()""", (worker_id, state))


def retire(cur, worker_id: str) -> None:
    """Graceful stop: remove the row so the status changes at once instead of after FRESH_S."""
    cur.execute("delete from public.worker_heartbeats where worker_id = %s", (worker_id,))


def prune(cur) -> None:
    cur.execute("delete from public.worker_heartbeats where last_seen < now() - make_interval(secs => %s)", (FORGET_S,))


def status(cur) -> dict:
    """online | busy | unavailable | unknown, from heartbeat freshness only (never guessed)."""
    cur.execute("""
        select count(*) filter (where last_seen >= now() - make_interval(secs => %(f)s)) as fresh,
               count(*) filter (where last_seen >= now() - make_interval(secs => %(f)s) and state = 'busy') as busy,
               count(*) as known,
               max(last_seen) as last_seen
        from public.worker_heartbeats""", {"f": FRESH_S})
    r = cur.fetchone()
    if r["fresh"]:
        state = "busy" if r["busy"] == r["fresh"] else "online"   # online = at least one worker free to take a job
    elif r["known"]:
        state = "unavailable"
    else:
        state = "unknown"
    return {"status": state, "last_seen": r["last_seen"]}
