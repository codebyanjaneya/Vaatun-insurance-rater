# Deployment handoff

The project owner is arranging hosting. This document lists what any host must provide. It does not recommend or
provision a provider.

## 1. Required services and resources

| Service | Purpose | Notes |
|---|---|---|
| Supabase project (Postgres + Auth + Storage) | Durable data, invite-only auth, private PDF bucket | Free tier is sufficient for review |
| Frontend host (Node.js ≥ 20.9) | `web/` (Next.js 16) | Needs only `NEXT_PUBLIC_*` variables |
| API host (Python ≥ 3.11) | `uvicorn backend.app.main:app` | Stateless; about 512 MB is enough (PyMuPDF for upload checks) |
| Worker host (Python ≥ 3.11) | `python -m backend.worker.main` | **Long-running process**, not a request-scoped function. Needs about 2 GB RAM for local OCR on large scans; disk is scratch only |
| Groq account | Live extraction (`qwen/qwen3.8-27b`) | Free tier; enable Zero Data Retention in the console (Organisation → Data Controls) |

The supplied challenge bundle (`insurance-rater-agent-challenge/`) must be present beside the code for the
**worker**, which reads the grids and the manifest, and for the **API**, which uses the manifest to recognise
sample policies. Alternatively, set `RATER_BUNDLE_DIR` to point at it. The challenge permits packaging these files
with the deployed application, but it is **not in the repository** (no confirmed public-redistribution permission): deliver it to the host separately, for example as a private build artifact or private storage copied in at build/start time, and verify it against its `MANIFEST.json` checksums.

## 2. Build and start commands

```bash
# API and worker (same image/repo)
pip install -e ".[backend]"
uvicorn backend.app.main:app --host 0.0.0.0 --port $PORT      # API
python -m backend.worker.main                                 # worker (separate process/service)

# Frontend
cd web && npm ci && npm run build && npm run start -- -p $PORT
```

## 3. Environment variables (names only)

API and worker:

- `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`;
- `SUPABASE_JWT_SECRET`, only for legacy HS256 projects;
- `STORAGE_BACKEND=supabase`, `STORAGE_BUCKET=policies`;
- `CORS_ORIGINS=<frontend origin>`;
- `ALLOW_EXTERNAL_UPLOADS` (see §4);
- `MAX_UPLOADS_PER_DAY`, `MAX_REPROCESS_PER_DAY`;
- `APP_ENV=production`.

Worker only: `RATER_PROVIDER=groq`, `GROQ_API_KEY` and optionally `GROQ_MODEL`.

Frontend: `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` and `NEXT_PUBLIC_API_BASE_URL`.

Never set any of the following in production:

- `RATER_ALLOW_MOCK_PROVIDER`, `RATER_ALLOW_REPLAY`, `RATER_CHECKPOINT_FALLBACK_DIR`, `RATER_OCR_CACHE_DIR`,
  `RATER_EXTRACTION_CACHE_DIR`;
- `RATER_ALLOW_EXTERNAL_UPLOADS`, which the worker refuses to start with.

## 4. Production provider restrictions

- `APP_ENV=production` plus `RATER_PROVIDER=groq` means mock and replay cannot start.
- **Sample policies** (matched by SHA-256 against the bundle manifest) are always eligible for extraction.
- **Reviewer uploads** (the unseen PDFs) are sent to Groq, redacted, only when **both** `ALLOW_EXTERNAL_UPLOADS=1`
  **and** the reviewer's `profiles.external_processing_allowed = true`. Turning this on for the hosted review is an
  explicit owner decision after reviewing the provider's privacy terms. Without it, uploads are stored and the job
  reports "processing is not authorised" (nothing is sent).

## 5. Database migrations (in order)

```
supabase/migrations/20261128000000_init.sql
supabase/migrations/20261128000100_storage.sql
supabase/migrations/20261128000200_withheld_ratings.sql
supabase/migrations/20261128000300_clarifications.sql
supabase/migrations/20261129000000_reprocess.sql
```

Apply them with `npx supabase link --project-ref <ref>` followed by `npx supabase db push`, or run them in this
order in the SQL editor. In the dashboard, disable public sign-ups (Authentication → Providers/Sign-up) and keep
the `policies` bucket private.

## 6. Health and readiness

- `GET /health` returns 200 when the API process is up.
- `GET /ready` returns 200 when the database is reachable.
- **Worker:** the log line `worker <id> started`. Jobs progress `queued → processing → completed`. A stuck
  `processing` job is reclaimed after its 600 s lease.

## 7. Worker persistence requirements

- Run **one or more** always-on worker processes; SKIP LOCKED makes several workers safe.
- No durable local disk is needed. Checkpoints and results are stored in Postgres.
- Restarts are safe: leases expire, jobs resume and finished pages are not re-sent.

## 8. Reviewer provisioning

1. Create the reviewer user: Supabase dashboard → Authentication → Add user, with a strong password.
2. Approve the account: `update public.profiles set approved = true where email = '<reviewer>';`
3. If approved for unseen uploads: `update public.profiles set external_processing_allowed = true where email = '<reviewer>';`
   and set `ALLOW_EXTERNAL_UPLOADS=1`.
4. Send the credentials privately, in the submission email or another agreed channel. Never put them in the
   repository.

## 9. Deployment and rollback

1. Back up the database (Supabase dashboard backup or `pg_dump`).
2. Apply new migrations. They are additive: new columns and constraints, no data rewrites.
3. Deploy the API and worker together, since they share `extraction/` and `rater/`. Then deploy the frontend.
4. Smoke test: `/health`, `/ready`, sign in, open the history list.

To roll back, redeploy the previous build. Existing analysis rows stay readable, because each holds its complete
result JSON. Revert the newest migration only if the previous code cannot run with the extra columns (it can;
they have defaults).

## 10. Hosted acceptance checklist

- [ ] Frontend URL loads over HTTPS; sign-up is disabled; the reviewer can sign in.
- [ ] Upload each of the four sample PDFs. Expected results: Go Digit TP 29.5% with OD not applicable; Tata AIG TP
      38% with OD not applicable; HDFC ERGO and Reliance ambiguous with candidates and reasons.
- [ ] Upload a PDF that is not one of the samples. It is processed (if authorised) or reported as not authorised;
      nothing is silently dropped.
- [ ] Status, rates, citations, confidence and the decision trace are visible; citation chips open the PDF page.
- [ ] Clarification creates a new version.
- [ ] History persists after a browser refresh and after closing and reopening the browser.
- [ ] History persists after signing out and back in.
- [ ] History persists after restarting the API and worker.
- [ ] History persists after a redeploy.
- [ ] Signed PDF links expire (around 120 s) and are reissued on reload.
- [ ] A second account cannot see the first account's documents (404).
- [ ] The worker logs show no secrets, signed URLs or policy content.
- [ ] `APP_ENV=production` is set and the UI shows live mode (no mock or replay notice).
