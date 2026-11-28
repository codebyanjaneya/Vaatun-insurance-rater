# Backend (FastAPI API + durable worker)

`rater/` (deterministic rating) and `extraction/` (PDF → facts) stay framework-free libraries; this package wraps
them with storage, auth, history and a job queue.

## Where data lives (persistence)

| What | Where | Survives refresh / sign-out / restart / redeploy because |
|---|---|---|
| Uploaded PDFs | Supabase Storage, private bucket `policies`, `{owner_id}/{document_id}.pdf` | stored outside the app container |
| Documents, consents, jobs, analyses, extraction checkpoints | Supabase Postgres (`supabase/migrations/`) | same |
| Container disk | scratch only | nothing durable is written there |

Each analysis row keeps the complete engine result (facts with citations, candidates, decision trace, unresolved
interpretations) as JSON, plus engine/prompt versions and the rate-file bundle hash.

## Run locally (no cloud account needed)

```
pip install -e ".[backend,test]"
npx supabase start            # local Postgres + Auth + Storage in Docker; applies supabase/migrations
# .env: DATABASE_URL, SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY from `npx supabase status -o env`
uvicorn backend.app.main:app --port 8000          # API
python -m backend.worker.main                     # worker (needs GROQ_API_KEY for real extraction)
```

Invite-only: public sign-up is disabled (`supabase/config.toml`; disable it in the hosted dashboard too). An
operator creates the user, then approves it: `update public.profiles set approved = true where email = '…';`

External extraction of non-sample uploads stays off unless BOTH `ALLOW_EXTERNAL_UPLOADS=1` and the account's
`profiles.external_processing_allowed = true` (operator-only). A consent record alone never enables it.

## API (v1)

| Method | Path | Notes |
|---|---|---|
| GET | `/health`, `/ready` | no auth |
| GET | `/v1/me` | approval, consent text/version, limits |
| POST | `/v1/documents` | multipart `file` + `consent_version` + three consent statements; 201 new, 200 duplicate |
| GET | `/v1/documents?limit=&before=` | history, newest first, opaque cursor |
| GET | `/v1/documents/{id}` | document, all jobs, analysis summaries |
| GET | `/v1/documents/{id}/file` | 120 s signed URL after ownership check |
| DELETE | `/v1/documents/{id}` | PDF, rows and checkpoints |
| GET | `/v1/jobs/{id}` | status, stage, progress, resume time |
| POST | `/v1/jobs/{id}/retry` | failed or partial jobs only |
| GET | `/v1/analyses/{id}` | incomplete results never contain a rating (kept in the worker-only `withheld_ratings` table) |

Job status: `queued`, `processing`, `completed`, `partial` (incomplete extraction, never a rating),
`quota_blocked` (resumes automatically at the provider reset), `failed`. Another user's object answers 404.

## Tests

`pytest backend/tests` starts a throwaway `postgres:16-alpine` container (or uses `BACKEND_TEST_DATABASE_URL`) and
uses scripted mock providers; no network, no Groq. `SUPABASE_LOCAL_TEST=1` additionally runs
`test_supabase_local.py` against the local Supabase CLI stack (real Auth tokens, Storage, PostgREST RLS).
