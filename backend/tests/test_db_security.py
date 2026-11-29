"""Database access configuration, read from the catalog (the same checks run against the local Supabase stack in
test_supabase_local.py): RLS everywhere, no anon access, authenticated may only SELECT the five user tables,
no client UPDATE/INSERT/DELETE, trigger function not callable by clients, a non-final analysis cannot hold a rating."""
import json

import psycopg
import pytest

CLIENT_READABLE = {"profiles", "upload_consents", "documents", "jobs", "analyses", "clarifications",
                   "document_consents"}


def catalog(pg_url):
    with psycopg.connect(pg_url) as c:
        tables = [r[0] for r in c.execute(
            "select relname from pg_class where relnamespace = 'public'::regnamespace and relkind = 'r'")]
        rls = dict(c.execute("select relname, relrowsecurity from pg_class "
                             "where relnamespace = 'public'::regnamespace and relkind = 'r'").fetchall())
        privs = {}
        for role in ("anon", "authenticated"):
            for t in tables:
                privs[(role, t)] = {p for p in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")
                                    if c.execute("select has_table_privilege(%s, %s, %s)",
                                                 (role, f"public.{t}", p)).fetchone()[0]}
        fn = {role: c.execute("select has_function_privilege(%s, 'public.handle_new_user()', 'EXECUTE')",
                              (role,)).fetchone()[0] for role in ("anon", "authenticated")}
    return tables, rls, privs, fn


def check_catalog(pg_url):
    tables, rls, privs, fn = catalog(pg_url)
    assert {"withheld_ratings", "extraction_checkpoints", "provider_quota", "storage_orphans"} <= set(tables)
    assert all(rls.values()), {t for t, on in rls.items() if not on}
    for t in tables:
        assert privs[("anon", t)] == set(), t
        assert privs[("authenticated", t)] == ({"SELECT"} if t in CLIENT_READABLE else set()), t
    assert fn == {"anon": False, "authenticated": False}


def test_catalog_security(pg_url):
    check_catalog(pg_url)


def test_non_final_analysis_cannot_store_a_rating(db, make_user):
    uid, _ = make_user()
    with db.service_tx() as cur:
        cur.execute("insert into public.upload_consents (owner_id, consent_version, text_sha256, statements) "
                    "values (%s, 'v', repeat('a', 64), '{}') returning id", (uid,))
        cid = cur.fetchone()["id"]
        cur.execute("insert into public.documents (owner_id, filename, sha256, size_bytes, page_count, storage_path, "
                    "consent_id) values (%s, 'p.pdf', repeat('b', 64), 1, 1, 'x', %s) returning id", (uid, cid))
        doc = cur.fetchone()["id"]
        cur.execute("insert into public.jobs (document_id, owner_id, status) values (%s, %s, 'partial') returning id",
                    (doc, uid))
        job = cur.fetchone()["id"]
    with pytest.raises(psycopg.errors.CheckViolation):
        with db.service_tx() as cur:
            cur.execute("insert into public.analyses (job_id, document_id, owner_id, outcome, is_final, result) "
                        "values (%s, %s, %s, 'rated', false, %s::jsonb)",
                        (job, doc, uid, json.dumps({"rating": {"od": {"rate_pct": "15"}}})))
    with pytest.raises(psycopg.errors.CheckViolation):
        with db.service_tx() as cur:
            cur.execute("insert into public.analyses (job_id, document_id, owner_id, outcome, is_final, od_rate, "
                        "result) values (%s, %s, %s, 'rated', false, 15, '{}'::jsonb)", (job, doc, uid))
