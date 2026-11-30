"""Deleting an account removes that account's stored PDFs (and nothing of anybody else's), also after a Storage failure."""
from backend.app.storage import NotFound
from backend.worker.main import Worker

from .conftest import policy_pdf, upload


def _paths(db, owner):
    with db.service_tx() as cur:
        cur.execute("select storage_path from public.documents where owner_id = %s", (owner,))
        return [r["storage_path"] for r in cur.fetchall()]


def test_deleting_an_account_cleans_its_stored_pdfs_only(db, storage, settings, client, make_user):
    a, ha = make_user()
    b, hb = make_user()
    for i in range(2):
        assert upload(client, ha, policy_pdf(salt=f"a{i}")).status_code == 201
    assert upload(client, hb, policy_pdf(salt="b")).status_code == 201
    pa, pb = _paths(db, a), _paths(db, b)
    assert len(pa) == 2 and len(pb) == 1 and all(p.startswith(f"{a}/") for p in pa)

    with db.service_tx() as cur:                       # what the Supabase dashboard / admin API does
        cur.execute("delete from auth.users where id = %s", (a,))
        cur.execute("select path from public.storage_orphans")
        assert sorted(r["path"] for r in cur.fetchall()) == sorted(pa)
        cur.execute("select count(*) as n from public.documents where owner_id = %s", (a,))
        assert cur.fetchone()["n"] == 0

    Worker(db, storage, provider=None, settings=settings).sweep_orphans()
    for p in pa:
        try:
            storage.get(p)
            raise AssertionError(f"{p} still stored")
        except NotFound:
            pass
    assert storage.get(pb[0])                          # the other account's PDF is untouched
    with db.service_tx() as cur:
        cur.execute("select count(*) as n from public.storage_orphans")
        assert cur.fetchone()["n"] == 0


def test_cleanup_runs_while_the_provider_quota_is_blocked(db, storage, settings, client, make_user):
    a, ha = make_user()
    assert upload(client, ha, policy_pdf(salt="q")).status_code == 201
    (p,) = _paths(db, a)
    with db.service_tx() as cur:
        cur.execute("insert into public.provider_quota (provider, blocked_until, reason) "
                    "values ('mock', now() + interval '1 hour', 'test')")
        cur.execute("delete from auth.users where id = %s", (a,))

    class Prov:
        name = "mock"

    assert Worker(db, storage, Prov(), settings).run_once() is False
    try:
        storage.get(p)
        raise AssertionError("still stored")
    except NotFound:
        pass


def test_a_failed_storage_delete_stays_queued_and_is_retried(db, storage, settings, client, make_user):
    a, ha = make_user()
    assert upload(client, ha, policy_pdf(salt="x")).status_code == 201
    (p,) = _paths(db, a)
    with db.service_tx() as cur:
        cur.execute("delete from auth.users where id = %s", (a,))

    class Down:
        def delete(self, path):
            raise RuntimeError("storage unavailable")

    Worker(db, Down(), provider=None, settings=settings).sweep_orphans()
    with db.service_tx() as cur:
        cur.execute("select path from public.storage_orphans")
        assert [r["path"] for r in cur.fetchall()] == [p]    # kept for the next sweep
    Worker(db, storage, provider=None, settings=settings).sweep_orphans()
    try:
        storage.get(p)
        raise AssertionError("still stored")
    except NotFound:
        pass
