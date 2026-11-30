# Deployment and build history (what was done, in order)

A plain record of how the Vaatun Rater was deployed, verified and hardened. It contains no credentials. For the
how-to instructions see `docs/DEPLOYMENT.md`; for results see `docs/VALIDATION.md`; for design see `docs/ARCHITECTURE.md`.

## 1. Final topology

| Part | Where | Notes |
|---|---|---|
| Frontend (Next.js 16) | Vercel | https://vaatun-insurance-rater-gamma.vercel.app |
| API (FastAPI) and worker | One AWS EC2 instance (2 vCPU, 8 GiB disk) | systemd units, nginx reverse proxy, Let's Encrypt IP-address certificate renewed by a systemd timer |
| Database, auth, files | Supabase | Postgres with RLS, Auth with sign-ups disabled, private Storage bucket `policies` |
| Extraction | Anthropic `claude-opus-5-5` | after local OCR and redaction; commission rates are computed deterministically from the supplied grids, never by the model |
| Spend control | Append-only ledger file on the instance | $0.75 per document, $2 per rolling 24 h, $5 lifetime, enforced in the application |

## 2. Timeline

1. **Repository and server.** Pulled the repository, connected to the EC2 instance over SSH (host key fingerprint verified),
   installed the API and worker under a dedicated service user with hardened systemd units (`ProtectSystem=strict`,
   explicit writable paths), nginx and a short-lived IP certificate. No Docker or Node on the server.
2. **Supabase.** Applied the migrations, disabled sign-ups, created the private `policies` bucket and two accounts (the
   owner and a shared demo reviewer). Database URL problems (missing `sslmode`, brackets, unencoded characters) were fixed
   with a helper that writes the secret without echoing it; a password pasted in chat was reset immediately.
3. **Vercel.** Deployed the frontend; set the Supabase URL and the browser-safe publishable key; allowed the app origin in
   the API's CORS settings.
4. **Provider switch.** Moved extraction from Groq to Anthropic (`RATER_PROVIDER=claude`). Added the Claude provider with
   per-document, daily and lifetime limits and a durable ledger (file-locked JSONL, reserve then settle, unsettled
   reservations counted at worst case, timeouts settled at worst case).
5. **Privacy hardening.** Local RapidOCR 1.2.3 (1.4.4 crashed and was pinned back), image-mask redaction of personal
   lines, text-layer masking of IDs and addresses, evidence validation of every quoted value, consent recorded per
   document with re-acceptance when the terms change, and a Delete action that removes the document, analyses, jobs,
   consent rows and the stored file.
6. **Release hardening.** Tata AIG shows the base-commission warning (GWP-based conditions may apply); Reliance mapping and
   grid-wording ambiguity are preserved; a missing RTO code or engine capacity becomes a question the user can answer;
   the ledger lives outside the application directory, is append-only (`chattr +a`) and survives redeploys.
7. **Registration-prefix recovery.** Go Digit sometimes lost the state/RTO prefix on the hosted run (about 1 in 2 runs).
   Fix: when no registration value is accepted, one bounded second request asks only for it (same provider, same budget,
   same evidence validation). Unit tested, and run once live with the real provider after the first answer had its
   registration removed: 2 calls, value recovered.
8. **Acceptance on the hosted system** (see `docs/VALIDATION.md` sections 8-10):
   - four supplied samples: Go Digit TP 29.5%, Tata AIG TP 38%, HDFC ERGO ambiguous (5 candidates), Reliance ambiguous (7);
   - an unseen synthetic Go Digit policy (GJ13) rated TP 47.5% from `4W SATP!E93`, identical to a calculation made
     independently from the workbook cells;
   - account isolation, two real accounts, 22 of 22 checks (404, never 403, for the other account's records; CORS only
     for the app origin);
   - delete verified in the database and in Storage; persistence verified after a from-scratch redeploy of the
     application directory (same documents and analysis counts, same ledger file and first-line hash, deletion of the
     ledger refused);
   - reviewer account: sign-in, consent, upload and processing of a synthetic PDF and of the Reliance sample.
9. **Reviewer access.** External processing of non-sample uploads needs both `ALLOW_EXTERNAL_UPLOADS=1` on the API and
   worker and `external_processing_allowed` on the reviewer profile. It is on for the shared reviewer account only.
   Uploads must be synthetic or de-identified (three consent ticks); Anthropic zero data retention is NOT verified.
10. **Repository hygiene.** Commit history was rewritten once to remove co-author trailers and force-pushed with
    `--force-with-lease` at the owner's request; file contents were unchanged. Commit hashes in older notes therefore differ.

## 3. Spending

Total Anthropic spend recorded by the ledger at the time of writing: about $1.72 of the $5 lifetime limit (the first
$0.73 was seeded for use before the ledger existed). Per-document cost is $0.04 to $0.24 (Reliance, 15 pages, is the most
expensive).

## 4. Problems met and how they were solved

| Problem | Fix |
|---|---|
| Registration prefix (`HR-26` clipped to `HR-2`, or dropped by the model) | narrowed mask snapping, then the bounded recovery request |
| Over-broad quote-contiguity rule rejected legitimate citations | reverted; heading-only rule |
| Address-column masking removed too much | tightened row and alignment limits |
| New consent version blocked Reprocess and re-upload | consent re-acceptance endpoint and UI |
| Supabase pooler circuit breaker, malformed database URLs | helper script, waiting out the breaker |
| Reviewer account recreated in the dashboard came back unapproved (every call 403) | profile approved again; the API correctly refused it meanwhile |
| macOS shell pitfalls (`zsh` globbing, CRLF files, `sed -i`) | quoted globs, CRLF-aware edits |

## 5. Known limitations

- Anthropic zero data retention and Console spending limits are unverified; the local ledger is the only enforced limit,
  and it is a single file on one instance (it survives application redeploys, not loss of the instance).
- Speed targets were not demonstrated beyond the measured hosted gain on Reliance (the 2-vCPU instance dominates).
- A failed upload has no Delete button in the UI.
- The Go Digit RTO failure rate was not re-measured with many paid runs after the fix.
- Applicability: a grid whose only period evidence is a consistent label is confirmed with medium confidence and a visible
  caveat; an inconsistent or missing period withholds the rate (see `docs/ARCHITECTURE.md`).

## 6. Release 33aa7ed (deployed 2026-11-30; see VALIDATION.md section 12)

Deployed to EC2 (API and worker) and Vercel on 2026-11-30, including the review pass below and the fixes of
VALIDATION.md section 11. The notes below describe the review pass as it was before deployment.

### Review pass contents (originally listed as not deployed)

The latest commit contains a review pass over the rating, evidence and trace paths. It passes the Python test suite
but is **not deployed** to the server or Vercel, and the web (TypeScript) side of it is not done:

- derived `business_type` fact (renewal when current and previous insurer agree after normalization, citing the pages);
- facts the user supplies are labelled as the user's, and rates that depend on them carry that condition
  (`conditions` on the result and on each candidate);
- a withheld rate (grid period not established) survives only as a conditional candidate stating that condition;
- traces show the normalization step, steps shared by all candidates, footnotes that were checked but not applied;
- compatible partial add-on evidence ("Nil Depreciation Cover" vs a longer list) is no longer reported as a conflict;
- regression tests in `tests/test_review_fixes.py` (Reliance mapping and H3 verified against the original workbook).

Still open for that pass: readiness summary naming the blockers in the web UI, UI and export wording for the new
fields, local upload-flow checks (fuel unknown and manual), and a redeploy.
