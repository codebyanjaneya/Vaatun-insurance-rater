# Architecture (Vaatun Rater)

This note covers the system design, data flow, assumptions, failure modes and trade-offs of this independent
submission to the Vaatun Insurance Rater Agent challenge (not an official Vaatun product). Code paths are relative to
the repository root.

**Deployment shape:** Vercel (frontend) → Render free tier (API only; no OCR models or Groq credentials) → Supabase
(Postgres with RLS, Auth, private Storage, durable job queue) ← processing worker on the owner's Windows computer
(local OCR, redaction, Groq extraction, deterministic rating), supervised by `scripts/run_worker.py`, reporting a
heartbeat (`public.worker_heartbeats`) that the API exposes only as online / busy / unavailable / unknown. When the
worker is offline, uploads are stored and queued and resume automatically.

## 1. Guiding principle: the LLM reads, the engine decides

A commission rate is the result of a conditional lookup. The inputs are insurer, RTO cluster, vehicle segment, fuel,
cc band, age, policy type, NCB, premium slab and footnotes, and the lookup runs over tables the insurer published.

- **Why not let an LLM decide the rate?**
  - The answer must be *reproducible*: the same inputs must give the same rate every time.
  - It must be *testable*: unit tests pin every grid traversal.
  - It must be *explainable*: every rate comes from a cited cell, row or footnote, through an ordered trace.
  - An LLM answer offers none of these. It can produce a plausible percentage that is in no grid, and it cannot be
    audited.
- **Why use an LLM at all?** The supplied policies are image-only scans with very varied layouts. Reading
  "Total Third Party Premium 3,791.00" off a page is a perception task, where a vision-language model is strong.
- **The boundary.**
  - `extraction/` turns a PDF into `PolicyFacts`: values, each with a page citation and a printed quote.
  - `rater/` turns `PolicyFacts` plus the grid files into a `RatingResult`, using deterministic Python only.
  - The LLM never sees a grid and never outputs a rate.

## 2. System overview

```mermaid
flowchart LR
  B[Browser - Next.js] -- Supabase Auth JWT --> A[FastAPI API]
  B -- sign-in --> SA[Supabase Auth]
  A -- RLS-scoped reads / owner-filtered writes --> PG[(Supabase Postgres)]
  A -- put / signed URL --> ST[(Supabase Storage - private bucket)]
  W[Worker] -- claim job (SKIP LOCKED, lease) --> PG
  W -- get PDF --> ST
  W -- redacted pages only --> G[Groq API]
  W -- deterministic rating --> R[rater/ + supplied grids]
  W -- analysis + checkpoints --> PG
  B -- polls job / reads analyses --> A
```

| Component | Responsibility | Does NOT |
|---|---|---|
| Frontend (`web/`) | Sign-in; upload with consent; progress; analysis workspace (PDF viewer, facts, evidence, rates, trace); clarification; retry/reprocess; history | Hold any server secret (only `NEXT_PUBLIC_*`); talk to Postgres directly |
| API (`backend/app/`) | Verifies tokens; validates uploads; stores PDFs; enqueues jobs; serves views; applies clarifications (deterministic re-rating); enforces ownership and limits | Run OCR or call the LLM |
| Worker (`backend/worker/`) | Claims jobs; runs `extraction.analyze_pdf` (OCR, redaction, LLM, validation, rating); heartbeats; writes results | Expose any endpoint |
| Postgres | Documents, consents, jobs (the queue), checkpoints, analyses, clarifications, quota state; RLS | — |
| Storage | Original PDFs, private bucket `policies/{owner}/{document}.pdf` | Serve public links (only 120 s signed URLs) |
| Groq | Structured fact extraction from redacted page images + OCR text | See unredacted pages, grids or rates |

## 3. Upload-to-analysis data flow

```mermaid
sequenceDiagram
  participant U as Browser
  participant A as API
  participant S as Storage
  participant D as Postgres
  participant W as Worker
  participant G as Groq
  U->>A: POST /v1/documents (PDF + 3 consent statements)
  A->>A: validate type, size <= 25 MB, pages <= 40, SHA-256 duplicate check, daily limit
  A->>S: put {owner}/{doc}.pdf
  A->>D: insert consent, document, job (queued)
  U->>A: poll GET /v1/jobs/{id}
  W->>D: claim job (FOR UPDATE SKIP LOCKED, lease 600 s)
  W->>S: get PDF
  W->>W: render + local OCR + redaction + triage
  W->>G: redacted pages (only if sample or authorised)
  G-->>W: JSON facts with page, label, quote
  W->>W: validate evidence, merge, cross-check, rate deterministically
  W->>D: fenced finish + analysis row (complete result JSON)
  U->>A: GET /v1/documents/{id}, /v1/analyses/{id}
```

## 4. Extraction pipeline (`extraction/`)

1. **Load** (`document.py`): PyMuPDF renders pages and reads any text layer. All four samples are image-only.
2. **Local OCR** (`localocr.py`): RapidOCR on ONNX Runtime, run in the worker. Line geometry is kept for evidence
   checks.
3. **Redaction** (`privacy.py`, `localocr.py`): masks the following before anything is sent:
   - label-associated personal fields (insured name, address, contact, policy/chassis/engine numbers);
   - identifier patterns and PIN-code address lines;
   - the registration *suffix* (the RTO prefix is kept, because it is a rating fact);
   - QR codes, barcodes and watermarks.

   A scanned page with no OCR text is never sent, because it could not be redacted.
4. **Triage:** only pages likely to hold rating facts are sent, in batches sized to the provider's token limits.
5. **Structured extraction** (`prompt.py`, `groq_provider.py`): one JSON object per field, each value with page,
   printed label and verbatim quote. The prompt treats document text as data, which resists prompt injection.
6. **Validation** (`response.py`, `evidence.py`, `identity.py`):
   - the quote must appear on the cited page;
   - the value must sit next to a label describing its field, and grouped labels such as
     "Make / Model / Variant" must line up slot by slot;
   - previous-policy sections are not current facts;
   - CPA needs an owner-driver label;
   - insurer, previous insurer, make and model must be printed exactly. A near-miss is corrected only to a unique
     near-identical text on the quoted line, and the correction is recorded;
   - invalid values (such as dates of 0001-01-01) are dropped;
   - cross-checks run, for example OD + TP against net premium.

   A rejected value becomes a *missing* fact with a recorded reason. It is never guessed.
7. **Merging:** case and spacing variants, and spellings of the same supported insurer, merge with all citations
   kept. Genuinely different values remain a **conflict**.
8. **Targeted recovery** (`recovery.py`): after a complete run, a second small request may target specific missing
   fields such as net premium or CPA. It is still validated the same way.
9. **Derived facts:** the RTO code is derived from the printed registration prefix ("GA-07" becomes `GA07`, only for
   valid state codes) and shown as *Derived*, with the registration's citation.

## 5. Deterministic rating (`rater/`)

- **Registry** (`registry.py`): maps the insurer to its grid files in the supplied bundle and verifies them against
  the bundle's `MANIFEST.json` checksums.
- **Adapters** (`rater/insurers/`): one per insurer. Each parses the original file format (openpyxl for XLSX,
  pdfplumber for the HDFC ERGO PDF) and records a citation for every lookup: file, sheet and cell for XLSX; file,
  page and row for PDF.
  - **Go Digit** (XLSX): RTO to cluster (`4W  RTO`), then segment by fuel and cc, then age band, then `4W SATP`.
    The package / new-business sheets apply where they exist.
  - **Tata AIG** (XLSX): cluster columns times segment rows on `Pvtcar`, with conditions from `General Guidelines`.
    There is no RTO-to-cluster or model-to-segment table, so the engine relies on rate invariance and states that
    in the trace.
  - **Reliance** (XLSX): RTO list to region, then make/model segment and fuel, then the region rate. Footnote
    adjustments (for example the `<1000cc` rule in `H3`) are explicit, interpretable steps.
  - **HDFC ERGO** (PDF): zone, package/SAOD, NCB, premium slab. The grid publishes no TP rate.
- **Engine** (`engine.py`):
  - enumerates every dimension the grid needs;
  - business type follows the challenge rule: same current and previous insurer means renewal;
  - each dimension resolves from a **fact**, a **derived** value, a **user-provided** value, a **conflict**, an
    **unknown** or a grid **interpretation**;
  - the engine evaluates every combination of the remaining possibilities;
  - if every combination gives the same rate, the result is `resolved` ("rate invariance");
  - if they differ, the result is `ambiguous`, with the candidates listed together with the conditions that
    produce them, and a clarification question where a policy fact would decide it;
  - if the grid does not cover the policy, the result is `unsupported`;
  - OD and TP are separate components with explicit applicability: `applicable`, `not_applicable` (stand-alone TP
    has no OD), `not_published`, `not_payable` or `undetermined`.
- **Confidence:** `high`, `medium` or `low`, with reasons such as reduced-confidence facts, invariance used, grid
  applicability (period label only) and recorded fact issues.
- **Trace:** an ordered list of steps (facts, mapping, grid validity, lookups, footnotes, result), each with its
  citations.

### Missing facts, conflicts and genuine ambiguity

| Situation | Behaviour | Example |
|---|---|---|
| Decisive fact missing | `ambiguous`; candidates by value; clarification question | Reliance: fuel not printed (petrol 17.5% vs diesel 5% OD) |
| Conflicting printed values | Both kept with citations; branches evaluated; resolved only if both give the same rate | HDFC: NCB 35% vs 25% |
| Grid wording genuinely unclear | Recorded as an *unresolved interpretation* with its source; never asked of the user, because a policy cannot answer it | HDFC: rate on OD-only or the whole package premium; slab measured on which premium |
| Insurer or segment outside the grids | `unsupported` with the reason (high confidence that no rate exists in the supplied files) | Any non-supported insurer |
| Insurer could not be read reliably | The insurer fact is missing, so `ambiguous` plus an insurer question, never a confident `unsupported` | Rejected identity value |

## 6. Durable jobs (`backend/worker/`)

- **Queue:** the `public.jobs` table.
  - Claims use `FOR UPDATE SKIP LOCKED`, so several workers can run safely.
  - A partial unique index allows **one active job per document**.
- **Leases:**
  - a claim sets a 600 s lease; a heartbeat thread renews it every 60 s;
  - finishes are **fenced**: only the lease holder can write a result;
  - a crashed worker's job is reclaimed after the lease expires, and attempts are counted;
  - after `max_attempts` the job fails with `worker_lost`.
- **Checkpoints:** every finished extraction task (the model JSON for a redacted batch) is committed immediately to
  `extraction_checkpoints`. A retry, a quota resume or a crash recovery re-sends nothing that already finished.
  Checkpoints never contain OCR text or images.
- **Outcomes:**
  - `completed`: a final analysis;
  - `partial`: incomplete extraction. The rating is withheld from clients and kept in the worker-only
    `withheld_ratings` table;
  - `quota_blocked`: the provider limit was hit. The job pauses until the provider's reset time and resumes
    without counting an attempt;
  - transient errors are retried with backoff (60 s, 300 s, 1,500 s);
  - `failed`: with an error code such as `external_processing_not_authorized`, `ocr_unavailable`,
    `replay_cache_miss` or `extraction_failed`.
- **Retry vs Reprocess:**
  - **Retry** (`POST /v1/jobs/{id}/retry`) re-queues a failed or partial job of the same kind. Finished pages are
    reused.
  - **Reprocess** (`POST /v1/documents/{id}/reprocess`, `{"confirm": true}`) applies to completed documents only.
    It checks ownership, the active-job rule, the current consent version, external authorization (checked again
    by the worker) and a daily limit. It then runs the **current** pipeline on the stored PDF.
    - Its checkpoints live in their own namespace, so the provider is called afresh, but a retried reprocess still
      resumes.
    - An incomplete or failed reprocess stores **no** analysis, so the earlier completed analysis stays current.

## 7. Versioning and provenance

- **Analysis rows are append-only.** Each one stores the complete result JSON along with the engine version,
  prompt version, model and grid-bundle hash.
- `source` is one of:
  - `extraction`;
  - `clarification` (`parent_analysis_id` points to the answered version, and a `clarifications` row keeps the
    questions and answers verbatim);
  - `reprocess` (`reprocess_of` points to the version that was current).
- History is linear: only the newest version can be clarified, and a database constraint allows one clarification
  per parent.
- Facts carry `source`: `extracted`, `user` (shown as *Provided by you*) or `derived`. User answers never overwrite
  printed facts and are not carried into a reprocessed extraction.

## 8. Security, authorization and privacy

- **Authentication:** Supabase Auth, invite-only (public sign-up disabled). The API verifies the signature, expiry,
  issuer and audience of each access token, using JWKS or a legacy HS256 secret.
- **Authorization:**
  - an operator approves each account (`profiles.approved`);
  - user-facing reads run as role `authenticated` with JWT claims, so **row-level security** applies to the
    backend's own reads;
  - writes use explicit owner filters;
  - another user's object returns `404`, never `403`, so its existence is not revealed;
  - clients have no write grants at all.
- **Storage:** private bucket. PDFs are reached only through 120 s signed URLs issued after an ownership check.
- **External-processing boundary:**
  - the challenge's sample policies (identified by their SHA-256 in the bundle manifest) may be extracted
    externally;
  - any other upload needs **both** the server switch `ALLOW_EXTERNAL_UPLOADS=1` **and** operator approval of the
    account (`external_processing_allowed`). This is checked at enqueue and again in the worker;
  - the per-upload consent record (wording hash, version, statements) is required but never sufficient on its own;
  - only redacted images and redacted OCR text leave the server.
- **Production guard:** with `APP_ENV=production`, the mock and replay providers refuse to start.
- **Logs:** HTTP client request logging is silenced. No tokens, signed URLs or policy content are logged.
- **Limits:** 25 MB and 40 pages per PDF; 20 uploads and 10 reprocess runs per user per day; one active job per
  document.

## 9. Failure modes

| Failure | Handling |
|---|---|
| Provider rate/quota limit | `quota_blocked`, auto-resume at reset, finished pages kept |
| Provider timeout / truncated output | Automatic batch split, retries with backoff, then `partial` (rating withheld) or `failed` |
| Worker crash | Lease expires, job re-claimed, checkpoints reused |
| Redaction impossible (no OCR text) | Page never sent; job fails with "nothing was sent" |
| Model misreads a value | Evidence and identity validation reject or correct it with a recorded reason; the fact goes missing, which leads to a question or ambiguity |
| Prompt injection in the PDF | Document text is data; output must match a strict schema and quotes are checked against OCR |
| Document deleted mid-job | Cascade delete; fenced finish fails; nothing is written |
| Reprocess fails | No new version; the earlier analysis stays current |

## 10. Trade-offs and scaling limits

- **Local OCR plus redaction before the LLM** costs worker CPU and memory (ONNX models, about 1–2 GB peak on large
  scans), but keeps personal data out of the external call.
- **Free-tier Groq** keeps cost at zero, but daily and per-minute limits bound throughput. The queue absorbs bursts
  by pausing.
- **One adapter per insurer** means new insurers need code. That keeps each traversal explicit, tested and citable
  rather than generic and fragile.
- **Rate invariance** resolves cases where a missing fact does not change the answer. It is reported in the
  confidence explanation, never hidden.
- **Single-region Postgres queue** is suitable for review-scale traffic (one or a few workers). High volume would
  need horizontal workers, which SKIP LOCKED already supports, and a paid provider tier.
- **Grids are packaged with the app** (bundle checksummed). Uploading new grids is out of scope.

## 11. Assumptions

- The supplied grids are authoritative. Where they lack a table (Tata AIG RTO mapping, HDFC ERGO TP), the gap is
  reported and not filled.
- A grid's applicability period is taken from its folder or file label when the file states none. This is shown
  as reduced confidence.
- "Max CD2" (Go Digit) is reported as published, with its "maximum" wording noted.
- Business type follows the challenge rule (same insurer means renewal).
