# Deployment guide

Selected architecture (zero budget):

| Part | Where | Notes |
|---|---|---|
| Frontend (`web/`, Next.js 16) | **Vercel** (Hobby) | Only `NEXT_PUBLIC_*` variables; no secrets |
| API (`backend/app`, FastAPI) | **Render** free web service | API only; does not load OCR models and needs no Groq key; sleeps when idle (the frontend shows "Starting the rating service" and retries safe requests) |
| Database, Auth, Storage, job queue | **Supabase** free project | Postgres with RLS, invite-only Auth, private bucket `policies` |
| Processing worker (OCR, redaction, Groq extraction, deterministic rating) | **Owner's Windows computer** | Supervised local process connected to Supabase over TLS |
| Extraction model | **Groq** free tier | Global ZDR and Inference APIs ZDR enabled by the owner |

**The application is not fully cloud-hosted.** When the owner's computer is off or offline, uploads are still
accepted and stored, the policy page shows "Safely queued: processing is temporarily offline", and processing starts
automatically when the worker runs again.

This is an independent recruitment challenge submission, not an official Vaatun product.

## 0. Current production deployment (EC2 + Claude)

The table above is the original zero-budget plan. The deployment actually in use (2026-11-29) differs as follows; the
sections below remain accurate for Supabase and Vercel and are otherwise kept for reference.

| Part | Where |
|---|---|
| Frontend | Vercel (unchanged), `NEXT_PUBLIC_API_BASE_URL=https://<ec2-ip>` |
| API **and** worker | One AWS EC2 instance (Ubuntu 24.04, 2 vCPU, 8 GiB) as two systemd units (`vaatun-api` on 127.0.0.1:8000, `vaatun-worker`), no Render, no laptop worker. nginx terminates TLS with a Let's Encrypt **IP-address** certificate (short-lived, renewed by a systemd timer) |
| Extraction | Claude (`RATER_PROVIDER=claude`, `claude-opus-5-5`) instead of Groq |
| Install | `pip install -e ".[backend]"` in a Python 3.12 venv (`rapidocr_onnxruntime` is pinned to 1.2.3: later releases rename the attributes `extraction/localocr.py` tunes and require Python < 3.13) |

**Two Anthropic providers exist in the code.** `RATER_PROVIDER=claude` (`extraction/claude_provider.py`, 
`claude-opus-5-5`, `ANTHROPIC_MAX_DOCUMENT_USD` / `ANTHROPIC_DAILY_BUDGET_USD` / `ANTHROPIC_TOTAL_BUDGET_USD`, ledger 
`ANTHROPIC_LEDGER_PATH`) is what the hosted deployment runs and what the acceptance tests cover. 
`RATER_PROVIDER=anthropic` (`extraction/anthropic_provider.py`, `extraction/ledger.py`, `scripts/eval_extraction.py`) is a 
separate evaluation provider limited to Haiku 5.5 / Sonnet 5.5 with its own budget variables 
(`ANTHROPIC_BUDGET_USD`, `ANTHROPIC_DOC_BUDGET_USD`, `ANTHROPIC_LEDGER`); it is not used in production and shares no 
ledger with `claude`. Set only one provider's variables in the worker environment.

Claude worker settings (`/etc/vaatun/worker.env`, never in Git): `RATER_PROVIDER=claude`, `ANTHROPIC_API_KEY`,
optional `ANTHROPIC_MODEL`. Do **not** put the key in the API environment.

**Spending limits (enforced in code, before each request).** Every call first reserves its worst case (estimated input
plus the full `max_tokens` output) and is refused if it would break a limit; the actual cost is then written to an
append-only ledger (`runtime/anthropic-spend.jsonl`) that survives restarts. Defaults: **$0.75 per document**
(`ANTHROPIC_MAX_DOCUMENT_USD`), **$3.00 per rolling 24 h** (`ANTHROPIC_DAILY_BUDGET_USD`; reaching it pauses the queue
like a provider quota and resumes by itself), **$10.00 lifetime** (`ANTHROPIC_TOTAL_BUDGET_USD`), output capped at 8,000
tokens per call. A model with no known price is refused (a zero price would defeat the limits). These limits protect
against bugs and runaway reprocessing; the hard backstop is the spend limit and credit balance in the Anthropic
Console, which only the account owner can set. Seed the ledger with any spend made before it existed.

**Data retention is provider-specific.** Anthropic Zero Data Retention is an agreement per organization (it is not the
default and does not carry over from Groq); it must be confirmed for the account that owns the API key, and some models
require 30-day retention. Until that is confirmed, process only synthetic or de-identified documents (the consent text
says so and names the provider), keep `ALLOW_EXTERNAL_UPLOADS=0` and do not enable `external_processing_allowed` for
real customers.

## 1. Supabase

1. Create a project (a region close to the users, e.g. Mumbai).
2. Apply the migrations, in this order. With the Supabase CLI (v3), production commands need `--remote`
   (the default target is the local stack): `npx supabase login`, `npx supabase link --project-ref <ref>`,
   `npx supabase db push --remote --dry-run`, `npx supabase db push --remote`, then
   `npx supabase migration list --remote` (the database password is entered at the prompt, never on the command
   line or in chat). Alternatively run the files in the SQL editor in this order:

   ```
   supabase/migrations/20261128000000_init.sql
   supabase/migrations/20261128000100_storage.sql          (creates the private bucket `policies`)
   supabase/migrations/20261128000200_withheld_ratings.sql
   supabase/migrations/20261128000300_clarifications.sql
   supabase/migrations/20261129000000_reprocess.sql
   supabase/migrations/20261130000000_worker_heartbeat.sql (worker heartbeat; RLS on, no client access)
   ```

   All migrations are additive (new tables, columns and constraints with defaults; no data rewrites).
3. **Authentication:** keep the Email provider enabled (password sign-in) and turn **off** new-user sign-ups.
   Set the Site URL to the Vercel production URL (`https://<app>.vercel.app`) and add it to the allowed redirect
   URLs. The app signs in with email and password and does not use magic links or OAuth.
4. **Storage:** confirm the bucket `policies` is private (the migration enforces `public = false`).
5. **Connection strings:** use the **connection pooler** URI (Render and most home networks are IPv4-only) and
   append `?sslmode=require`. The API uses it for `DATABASE_URL`; the worker uses it too.
6. **Keys** (Project Settings → API Keys): the project URL; the **publishable** key → Vercel only
   (`NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`); the **legacy `service_role`** key (JWT, "Legacy API keys" tab) →
   Render API and worker only (`SUPABASE_SERVICE_ROLE_KEY`). The backend sends this key as both `apikey` and
   `Authorization: Bearer` to Storage; the newer `sb_secret_…` keys have not been tested with it.
   **Legacy key retirement:** Supabase has announced the retirement of the legacy JWT-based API keys (`anon`,
   `service_role`); this project's research (2026-11-28) recorded them as available until early 2027. Check the
   dashboard notice for the exact date and, before it, switch to an `sb_secret_…` key and re-test uploads and signed
   PDF links.
7. **User-token verification:** Project Settings → JWT Keys. With an asymmetric signing key (**ECC P-256**, the
   current key of this project) the API verifies tokens through the project's JWKS
   (`/auth/v1/.well-known/jwks.json`, ES256) and `SUPABASE_JWT_SECRET` stays **unset**. Only a project still on the
   legacy HS256 shared secret needs `SUPABASE_JWT_SECRET`.
8. **Reviewer accounts** (invite-only):
   1. Authentication → Add user (email + strong password).
   2. `update public.profiles set approved = true where email = '<reviewer email>';`
   3. Only if the owner authorises processing of reviewer PDFs: `update public.profiles set
      external_processing_allowed = true where email = '<reviewer email>';` **and** set `ALLOW_EXTERNAL_UPLOADS=1`
      on the API. Until then reviewer PDFs are stored but not sent to Groq ("processing is not authorised"); the
      challenge sample policies are always processed.
   4. Send credentials privately (never in the repository).
   5. **Source access (AGPL-3.0):** give each reviewer read access to the private GitHub repository (or another
      no-charge way to obtain the exact deployed source); the app's public `/license` page points to it.

## 2. Render (API)

Create a **Web Service** from the repository (connect the private GitHub repo).

| Setting | Value |
|---|---|
| Runtime | Python (set `PYTHON_VERSION` to a Python 3.12+ version Render supports) |
| Build command | `pip install -e ".[backend]"` |
| Start command | `uvicorn backend.app.main:app --host 0.0.0.0 --port $PORT` |
| Health check path | `/health` (readiness incl. database: `/ready`) |

Environment variables (names only; values in the Render dashboard):

| Variable | Value / note |
|---|---|
| `APP_ENV` | `production` (fail-fast configuration checks; mock/replay impossible) |
| `DATABASE_URL` | Supabase pooler URI with `sslmode=require` |
| `SUPABASE_URL` | `https://<ref>.supabase.co` (token issuer is always verified) |
| `SUPABASE_SERVICE_ROLE_KEY` | service-role/secret key |
| `STORAGE_BACKEND` / `STORAGE_BUCKET` | `supabase` / `policies` |
| `CORS_ORIGINS` | exact Vercel production origin, e.g. `https://<app>.vercel.app` (comma-separated if several) |
| `ALLOW_EXTERNAL_UPLOADS` | `0` until the owner authorises reviewer-PDF processing |
| `MAX_UPLOADS_PER_DAY`, `MAX_REPROCESS_PER_DAY` | optional limits (defaults 20 and 10) |
| `RATER_BUNDLE_DIR` | directory containing the challenge `MANIFEST.json` (see below) |

**Challenge manifest for the API.** The API marks an upload as a challenge sample by its SHA-256 in the bundle's
`MANIFEST.json`, and the worker trusts that flag. With `APP_ENV=production` the API refuses to start without it.
The API needs only this small file (hashes and paths, no grid content): add it as a private **Secret File** named
`MANIFEST.json` in the Render service and set `RATER_BUNDLE_DIR` to the secret-file directory (Render mounts secret
files under `/etc/secrets`). If secret files are unavailable on the plan, deliver the file another private way;
never commit it.

Do **not** set on Render: `GROQ_API_KEY`, `RATER_PROVIDER`, `RATER_ALLOW_MOCK_PROVIDER`, `RATER_ALLOW_REPLAY`,
`RATER_CHECKPOINT_FALLBACK_DIR`, `RATER_OCR_CACHE_DIR`, `RATER_EXTRACTION_CACHE_DIR`,
`RATER_ALLOW_EXTERNAL_UPLOADS`. The build installs the full Python dependency set (including the OCR packages),
but the API process never imports the OCR stack or the Groq SDK (verified: only PyMuPDF is loaded, for upload
checks); measured peak memory locally about 165 MB.

The free web service sleeps after a period without traffic; the first request then takes up to about a minute.
The frontend shows "Starting the rating service" and retries only safe requests; uploads and other changes are sent
once, after a `/health` wake-up check. There is no keep-alive.

## 3. Vercel (frontend)

Import the repository, set **Root Directory** to `web`, framework Next.js (default `npm run build`).

| Variable | Value |
|---|---|
| `NEXT_PUBLIC_SUPABASE_URL` | `https://<ref>.supabase.co` |
| `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | publishable (anon) key |
| `NEXT_PUBLIC_API_BASE_URL` | `https://<service>.onrender.com` |
| `NEXT_PUBLIC_SOURCE_CODE_URL` | the repository URL shown on the public `/license` page (AGPL source offer) |

After the first deployment, put the production URL into Render `CORS_ORIGINS` and the Supabase Site URL. Uploads go
straight from the browser to the Render API, so Vercel's request-size limits do not apply.

## 4. Worker (owner's Windows computer)

1. `pip install -e ".[backend]"` in the repository folder (Python 3.11+).
2. Put the full challenge bundle in `insurance-rater-agent-challenge\` (or set `RATER_BUNDLE_DIR`); it is checked
   against its `MANIFEST.json` checksums at every start. Never commit it.
3. Copy `.env.worker.example` to `.env.worker.production` (git-ignored) and fill in `DATABASE_URL` (pooler,
   `sslmode=require`), `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `GROQ_API_KEY`; keep `APP_ENV=production` and
   `RATER_PROVIDER=groq`. Keep it separate from the development `.env`.
4. Check, then start:

   ```powershell
   python -m backend.worker.main --check --env-file .env.worker.production
   python scripts\run_worker.py --env-file .env.worker.production
   ```

- **Startup checks:** production settings (mock/replay switches refused), Python modules, TLS for a remote
  database, bundle checksums, database reachable and migrated, Groq key present (no inference call). A failure
  exits with code 2 and is never restarted in a loop; values are never printed.
- **One worker per computer** (OS file lock). **Supervisor:** restarts after an unexpected exit (10, 30, 60, 120,
  300 s), gives up after 6 crashes in 15 minutes; if the supervisor itself is killed, the worker stops after its
  current job instead of running on.
- **Stop:** Ctrl+C finishes the current job, then exits; a second Ctrl+C exits at once (the job resumes from its
  checkpoints; nothing is sent twice).
- **Health:** heartbeat every 20 s; reviewers see only online / busy / unavailable / unknown
  (`GET /v1/worker-status`); "unavailable" after about 75 s without a heartbeat.
- **Interruptions** (sleep, restart, internet loss): database errors are retried with backoff; leases (600 s) expire
  and jobs resume from checkpoints. Keep the computer plugged in with sleep disabled during the review window.
- **Logs:** console and `runtime\logs\worker-YYYYMMDD.log` (no secrets or policy content).

## 5. Health and readiness

- API: `GET /health` (process up), `GET /ready` (database reachable).
- Worker: `worker w-… started` in its log; `GET /v1/worker-status` (signed in).
- Jobs: `queued → processing → completed`; quota exhaustion pauses and resumes automatically.

## 6. Deployment and rollback

1. Back up the database (dashboard backup or `pg_dump`).
2. Apply new migrations (additive).
3. Deploy the API and restart the worker (they share `extraction/` and `rater/`), then the frontend.
4. Smoke test: `/health`, `/ready`, sign in, history, worker status.

Roll back by redeploying the previous build; each analysis row holds its complete result JSON, so older rows stay
readable.

## 7. Hosted acceptance checklist

- [ ] Frontend loads over HTTPS; sign-up is disabled; the reviewer can sign in.
- [ ] The four sample PDFs: Go Digit TP 29.5% (OD not applicable); Tata AIG TP 38% (OD not applicable); HDFC ERGO
      ambiguous (grid interpretation); Reliance ambiguous (fuel clarification + grid interpretation).
- [ ] A non-sample PDF is processed (if authorised) or reported as not authorised; nothing is silently dropped.
- [ ] Rates, citations, confidence, readiness, "Why this rate?" and the trace are visible; citations open the page.
- [ ] Clarification creates a new version; report export and JSON download work for each version.
- [ ] With the worker stopped, an upload shows "Safely queued"; starting the worker processes it automatically.
- [ ] History persists after refresh, browser restart, sign-out/in, API restart, worker restart and a redeploy.
- [ ] Signed PDF links expire (about 120 s) and are reissued.
- [ ] A second account cannot see the first account's documents or reports (404).
- [ ] Logs show no secrets, signed URLs or policy content; the UI shows live mode (no mock or replay notice).
- [ ] First request after the API has slept shows the "Starting the rating service" notice, then succeeds.

## 0.1 Release steps for this version (owner)

1. **Database:** apply the additive migration `supabase/migrations/20261201000000_document_consents.sql`
   (`npx supabase db push --remote --dry-run`, then `--remote`). Nothing existing changes.
2. **Code on the EC2 host:** deploy the commit to `/opt/vaatun/app` (the API and the worker share it), then
   `sudo -u vaatun /opt/vaatun/venv/bin/python -m pip install --no-cache-dir "anthropic>=0.116" "rapidocr_onnxruntime==1.2.3"`
   (already installed on the current host), and restart `vaatun-api` and `vaatun-worker`.
3. **Seed the spend ledger once** with the spend made before the ledger existed (estimate USD 0.7293 at list prices;
   replace by the Anthropic Console figure when known; the key makes it safe to repeat):
   `sudo -u vaatun env PYTHONPATH=/opt/vaatun/app /opt/vaatun/venv/bin/python scripts/seed_spend_ledger.py --usd 0.73
   --key pre-ledger-2026-11-29 --at 2026-11-29T16:50:00Z`
4. **Limits** (worker environment; defaults 0.75 / 3.00 / 10.00): `ANTHROPIC_MAX_DOCUMENT_USD=0.50`,
   `ANTHROPIC_DAILY_BUDGET_USD=2.00`, `ANTHROPIC_TOTAL_BUDGET_USD=5.00`. A document with many pages is stopped when the
   next call could exceed its limit and is reported incomplete; raise the document limit if reviewers upload long files.
   Set a spend limit in the Anthropic Console as the hard backstop.
5. **Vercel:** redeploy `web/` (new "Accept updated terms" and "Delete document" controls).
6. **Terms:** documents accepted under older terms need the owner of the document to accept the current terms (button
   on the policy page) before Reprocess/Retry; nothing earlier is modified.
7. **Verify:** `python scripts/acceptance_hosted.py` (two reviewer accounts), then upload the synthetic unseen policy
   (`python scripts/make_synthetic_unseen.py`; expected TP 47.5%, OD not applicable) only after the provider-processing
   authorisation for the test account has been given.

**What bounds the spend and what does not.** A call is refused before it is sent if reserving its worst case would break
the per-document, rolling-24-hour or lifetime limit; reservations are written to a durable, file-locked ledger shared by
every process, a killed request keeps counting at its worst case, and a timeout counts at its worst case. Not covered: the
ledger is a local file (deleting it resets the counters; a database-backed ledger would need a migration), prices are the
list prices in `extraction/claude_provider.py`, and the per-document count is per one-hour window of the same document.
