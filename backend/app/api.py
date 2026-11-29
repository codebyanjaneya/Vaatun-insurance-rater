"""HTTP API (v1). Every user-facing read runs through Database.user_tx (RLS applies); writes use service_tx with an
explicit owner filter. Another user's object answers 404, never 403, so existence is not revealed.

Partial (incomplete) extraction is never presented as a rating: analysis views report display_status
'incomplete', the summary rates are null and the stored result has no rating at all (the provisional rating lives
in public.withheld_ratings, which no client role can read). There is no parameter that reveals it.
"""
from __future__ import annotations

import base64
import os
import hashlib
import json
import logging
import re
import uuid
from datetime import datetime

from fastapi import APIRouter, Body, Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from psycopg import errors as pg_errors

from extraction.pipeline import is_sample_sha256

from .auth import AuthError, TokenVerifier, User
from . import clarify
from .config import CONSENT_STATEMENTS, CONSENT_TEXT, CONSENT_VERSION, Settings, validate_settings
from .db import Database
from .storage import LocalStorage, NotFound, Storage, StorageError, make_storage

log = logging.getLogger("backend.api")
ACTIVE = ("queued", "processing", "quota_blocked")
CONSENT_SHA256 = hashlib.sha256(CONSENT_TEXT.encode()).hexdigest()


def fail(status: int, code: str, message: str):
    raise HTTPException(status, detail={"code": code, "message": message})


# ------------------------------------------------------------------ views (the API contract)

def _iso(v):
    return v.isoformat() if isinstance(v, datetime) else v


def job_view(j: dict, provider_blocked_until=None) -> dict:
    return {"id": str(j["id"]), "document_id": str(j["document_id"]), "status": j["status"], "stage": j["stage"],
            "progress": j["progress"], "attempts": j["attempts"], "max_attempts": j["max_attempts"],
            "error_code": j["error_code"], "error_message": j["error_message"], "resume_at": _iso(j["resume_at"]),
            "kind": j.get("kind", "extract"),
            "next_attempt_at": _iso(j["next_attempt_at"]) if j["status"] in ("queued", "quota_blocked") else None,
            "provider_blocked_until": _iso(provider_blocked_until) if j["status"] == "queued" else None,
            "created_at": _iso(j["created_at"]), "started_at": _iso(j["started_at"]),
            "finished_at": _iso(j["finished_at"])}


def analysis_summary(a: dict | None) -> dict | None:
    if not a:
        return None
    final = a["is_final"]
    return {"id": str(a["id"]), "job_id": a["job_id"] and str(a["job_id"]), "outcome": a["outcome"], "is_final": final,
            "source": a.get("source", "extraction"),
            "parent_analysis_id": a.get("parent_analysis_id") and str(a["parent_analysis_id"]),
            "reprocess_of": a.get("reprocess_of") and str(a["reprocess_of"]),
            "display_status": "final" if final else "incomplete",
            "rating_status": a["rating_status"] if final else None,
            "confidence": a["confidence"] if final else None, "insurer_id": a["insurer_id"],
            "od": {"rate_pct": _num(a["od_rate"]), "applicability": a["od_applicability"]} if final else None,
            "tp": {"rate_pct": _num(a["tp_rate"]), "applicability": a["tp_applicability"]} if final else None,
            "engine_version": a["engine_version"], "prompt_version": a["prompt_version"],
            # provenance for lists: insurer typed by the user; mock (test data) vs real extraction
            "insurer_source": a.get("insurer_source", _src(a)),
            "extraction_provider": a.get("extraction_provider", _provider(a)),
            "created_at": _iso(a["created_at"])}


def _src(a: dict):
    return (((a.get("result") or {}).get("facts") or {}).get("insurer") or {}).get("source")


def _provider(a: dict):
    return ((a.get("result") or {}).get("extraction") or {}).get("provider")


def _num(v):
    return None if v is None else str(v)


def document_view(d: dict) -> dict:
    return {"id": str(d["id"]), "filename": d["filename"], "sha256": d["sha256"], "size_bytes": d["size_bytes"],
            "page_count": d["page_count"], "is_sample": d["is_sample"], "created_at": _iso(d["created_at"])}


SUMMARY_COLS = ("id, job_id, outcome, is_final, rating_status, confidence, insurer_id, od_rate, tp_rate, "
                "od_applicability, tp_applicability, engine_version, prompt_version, created_at, source, "
                "parent_analysis_id, reprocess_of, result->'facts'->'insurer'->>'source' as insurer_source, "
                "result->'extraction'->>'provider' as extraction_provider")


# ------------------------------------------------------------------ upload validation

def _clean_filename(name: str | None) -> str:
    base = re.split(r"[\\/]", name or "")[-1]
    base = re.sub(r"[\x00-\x1f\x7f]", "", base).strip()[:255]
    return base or "policy.pdf"


def inspect_pdf(data: bytes, max_pages: int) -> int:
    """Cheap structural check (no rendering, no OCR): real PDF, not encrypted, sane page count."""
    import fitz
    if not data.startswith(b"%PDF-"):
        fail(415, "not_a_pdf", "the file is not a PDF")
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception:
        fail(422, "invalid_pdf", "the PDF could not be opened")
    with doc:
        if doc.needs_pass or doc.is_encrypted:
            fail(422, "encrypted_pdf", "password-protected PDFs are not supported")
        if not 1 <= doc.page_count <= max_pages:
            fail(422, "page_count", f"the PDF must have between 1 and {max_pages} pages")
        return doc.page_count


# ------------------------------------------------------------------ app

def create_app(settings: Settings | None = None, *, db: Database | None = None, storage: Storage | None = None,
               verifier: TokenVerifier | None = None) -> FastAPI:
    settings = settings or Settings()
    if db is None:                      # real startup (tests inject db/verifier): fail fast in production
        validate_settings(settings)
    db = db or Database(settings.database_url)
    storage = storage or make_storage(settings)
    verifier = verifier or TokenVerifier(settings.supabase_url, settings.supabase_jwt_secret)

    app = FastAPI(title="Vaatun insurance rater API", version="1")
    app.state.db, app.state.storage, app.state.settings = db, storage, settings
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=False,
                       allow_methods=["GET", "POST", "DELETE"], allow_headers=["Authorization", "Content-Type"],
                       max_age=600)   # cache preflights 10 min; origins, methods and headers unchanged

    @app.exception_handler(StorageError)
    def _storage_error(_req, e):
        log.warning("storage error: %s", type(e).__name__)
        return JSONResponse({"detail": {"code": "storage_unavailable", "message": "file storage is unavailable"}},
                            503)

    def current_user(authorization: str | None = Header(default=None)) -> User:
        if not authorization or not authorization.lower().startswith("bearer "):
            fail(401, "unauthenticated", "sign in required")
        try:
            user = verifier.verify(authorization.split(" ", 1)[1].strip())
        except AuthError:
            fail(401, "unauthenticated", "invalid or expired session")
        with db.user_tx(user.id) as cur:
            cur.execute("select approved from public.profiles where user_id = %s", (user.id,))
            row = cur.fetchone()
        if not row or not row["approved"]:
            fail(403, "not_invited", "this account has not been approved for access")
        return user

    r = APIRouter(prefix="/v1")

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.get("/ready")
    def ready():
        with db.service_tx() as cur:
            cur.execute("select 1")
        return {"ok": True}

    @r.get("/me")
    def me(user: User = Depends(current_user)):
        with db.user_tx(user.id) as cur:
            cur.execute("select approved, external_processing_allowed from public.profiles where user_id = %s",
                        (user.id,))
            p = cur.fetchone()
        return {"user_id": user.id, "email": user.email, "approved": p["approved"],
                # local development runs the worker with the mock provider: the UI marks everything as test data
                "extraction_mode": {"mock": "mock", "groq-replay": "replay"}.get(os.environ.get("RATER_PROVIDER", ""),
                                                                                 "live"),
                "external_processing": p["external_processing_allowed"] and settings.allow_external_uploads,
                "consent": {"version": CONSENT_VERSION, "text": CONSENT_TEXT, "statements": CONSENT_STATEMENTS},
                "limits": {"max_upload_bytes": settings.max_upload_bytes, "max_pages": settings.max_pages,
                           "max_uploads_per_day": settings.max_uploads_per_day}}

    @r.get("/worker-status")
    def worker_status(user: User = Depends(current_user)):
        """Whether a processing worker is online, from heartbeat freshness. Only a state and a timestamp: no worker
        ids, machine names, addresses or counts."""
        from ..worker import health as worker_health
        try:
            with db.service_tx() as cur:
                s = worker_health.status(cur)
        except pg_errors.UndefinedTable:          # database not migrated yet: say so honestly
            return {"status": "unknown", "last_seen": None}
        return {"status": s["status"], "last_seen": _iso(s["last_seen"])}

    @r.post("/documents", status_code=201)
    def upload(response: Response, file: UploadFile = File(...), consent_version: str = Form(...),
               synthetic_or_deidentified: bool = Form(False), authorised_to_upload: bool = Form(False),
               storage_and_processing_understood: bool = Form(False), user: User = Depends(current_user)):
        if consent_version != CONSENT_VERSION:
            fail(422, "consent_outdated", "please review and accept the current upload terms")
        stmts = {"synthetic_or_deidentified": synthetic_or_deidentified,
                 "authorised_to_upload": authorised_to_upload,
                 "storage_and_processing_understood": storage_and_processing_understood}
        if not all(stmts.values()):
            fail(422, "consent_required", "all upload statements must be accepted")
        data = file.file.read(settings.max_upload_bytes + 1)
        if len(data) > settings.max_upload_bytes:
            fail(413, "too_large", f"the PDF must be at most {settings.max_upload_bytes // (1024 * 1024)} MB")
        pages = inspect_pdf(data, settings.max_pages)
        sha = hashlib.sha256(data).hexdigest()

        existing = _existing(user, sha)
        if existing:
            response.status_code = 200
            return existing
        with db.service_tx() as cur:
            cur.execute("select count(*) as n from public.documents where owner_id = %s "
                        "and created_at > now() - interval '1 day'", (user.id,))
            if cur.fetchone()["n"] >= settings.max_uploads_per_day:
                fail(429, "upload_limit", f"at most {settings.max_uploads_per_day} new uploads per day")

        doc_id = str(uuid.uuid4())
        path = f"{user.id}/{doc_id}.pdf"
        storage.put(path, data)                                # object first: a row never points at nothing
        try:
            with db.service_tx() as cur:
                cur.execute("insert into public.upload_consents (owner_id, consent_version, text_sha256, statements) "
                            "values (%s, %s, %s, %s::jsonb) returning id",
                            (user.id, CONSENT_VERSION, CONSENT_SHA256, _json(stmts)))
                consent_id = cur.fetchone()["id"]
                cur.execute("insert into public.documents (id, owner_id, filename, sha256, size_bytes, page_count, "
                            "storage_path, is_sample, consent_id) values (%s,%s,%s,%s,%s,%s,%s,%s,%s) returning *",
                            (doc_id, user.id, _clean_filename(file.filename), sha, len(data), pages, path,
                             is_sample_sha256(sha), consent_id))
                doc = cur.fetchone()
                cur.execute("insert into public.jobs (document_id, owner_id) values (%s, %s) returning *",
                            (doc_id, user.id))
                job = cur.fetchone()
        except pg_errors.UniqueViolation:
            _discard(path, "duplicate upload race")
            existing = _existing(user, sha)
            if existing:
                response.status_code = 200
                return existing
            raise
        except Exception:
            _discard(path, "document insert failed")
            raise
        log.info("upload accepted doc=%s pages=%d sample=%s", doc_id, pages, doc["is_sample"])
        return {"document": document_view(doc), "job": job_view(job), "duplicate": False}

    def _existing(user: User, sha: str):
        with db.user_tx(user.id) as cur:
            cur.execute("select * from public.documents where sha256 = %s", (sha,))
            doc = cur.fetchone()
            if not doc:
                return None
            cur.execute("select * from public.jobs where document_id = %s order by created_at desc limit 1",
                        (doc["id"],))
            job = cur.fetchone()
        return {"document": document_view(doc), "job": job and job_view(job), "duplicate": True}

    def _consent_version_of(cur, document_id) -> str | None:
        """Terms version in force for a document: its newest re-acceptance, else the consent it was uploaded under."""
        cur.execute("select coalesce("
                    "(select c.consent_version from public.document_consents dc join public.upload_consents c "
                    " on c.id = dc.consent_id where dc.document_id = %s order by dc.accepted_at desc limit 1), "
                    "(select c.consent_version from public.documents d join public.upload_consents c "
                    " on c.id = d.consent_id where d.id = %s)) as v", (document_id, document_id))
        row = cur.fetchone()
        return row and row["v"]

    def _discard(path: str, reason: str):
        try:
            storage.delete(path)
        except StorageError:
            with db.service_tx() as cur:
                cur.execute("insert into public.storage_orphans (path, reason) values (%s, %s) "
                            "on conflict do nothing", (path, reason))

    @r.get("/documents")
    def list_documents(limit: int = Query(20, ge=1, le=100), before: str | None = None,
                       user: User = Depends(current_user)):
        args, cond = [], ""
        if before:
            try:
                ts, bid = base64.urlsafe_b64decode(before.encode()).decode().split("|")
                args = [datetime.fromisoformat(ts), str(uuid.UUID(bid))]
            except (ValueError, UnicodeDecodeError):
                fail(422, "bad_cursor", "invalid cursor")
            cond = "where (d.created_at, d.id) < (%s, %s)"
        with db.user_tx(user.id) as cur:
            cur.execute(f"""
                select d.*, row_to_json(j) as job, row_to_json(a) as analysis
                from public.documents d
                left join lateral (select * from public.jobs where document_id = d.id
                                   order by created_at desc limit 1) j on true
                left join lateral (select {SUMMARY_COLS} from public.analyses where document_id = d.id
                                   order by is_final desc, created_at desc limit 1) a on true
                {cond} order by d.created_at desc, d.id desc limit %s""", (*args, limit + 1))
            rows = cur.fetchall()
        items = [{**document_view(d), "latest_job": d["job"] and job_view(_parse_ts(d["job"])),
                  "analysis": analysis_summary(_parse_ts(d["analysis"]) if d["analysis"] else None)}
                 for d in rows[:limit]]
        nxt = rows[limit - 1] if len(rows) > limit else None
        cursor = nxt and base64.urlsafe_b64encode(f"{nxt['created_at'].isoformat()}|{nxt['id']}".encode()).decode()
        return {"items": items, "next_cursor": cursor}         # opaque, URL-safe

    @r.get("/documents/{document_id}")
    def get_document(document_id: uuid.UUID, user: User = Depends(current_user)):
        with db.user_tx(user.id) as cur:
            cur.execute("select * from public.documents where id = %s", (document_id,))
            doc = cur.fetchone() or fail(404, "not_found", "document not found")
            cur.execute("select * from public.jobs where document_id = %s order by created_at desc", (document_id,))
            jobs = cur.fetchall()
            cur.execute(f"select {SUMMARY_COLS} from public.analyses where document_id = %s "
                        "order by created_at desc", (document_id,))
            analyses = cur.fetchall()
        blocked = _provider_blocked_until()
        return {"document": document_view(doc), "jobs": [job_view(j, blocked) for j in jobs],
                "analyses": [analysis_summary(a) for a in analyses]}

    @r.get("/documents/{document_id}/file")
    def document_file(document_id: uuid.UUID, user: User = Depends(current_user)):
        with db.user_tx(user.id) as cur:
            cur.execute("select storage_path from public.documents where id = %s", (document_id,))
            row = cur.fetchone() or fail(404, "not_found", "document not found")
        return {"url": storage.signed_url(row["storage_path"], settings.signed_url_ttl_s),
                "expires_in": settings.signed_url_ttl_s}

    @r.post("/documents/{document_id}/consent")
    def accept_updated_terms(document_id: uuid.UUID, response: Response, body: dict = Body(...),
                             user: User = Depends(current_user)):
        """The owner explicitly accepts the CURRENT processing terms for an existing document (needed before it can be
        reprocessed or retried after the terms changed). Adds a new consent record linked to the document; nothing
        earlier (consents, analyses, jobs) is modified."""
        if not isinstance(body, dict) or body.get("consent_version") != CONSENT_VERSION:
            fail(422, "consent_outdated", "please review and accept the current terms")
        stmts = {k: body.get(k) is True for k in CONSENT_STATEMENTS}
        if not all(stmts.values()):
            fail(422, "consent_required", "all statements must be accepted")
        with db.service_tx() as cur:
            cur.execute("select id from public.documents where id = %s and owner_id = %s for update",
                        (document_id, user.id))
            cur.fetchone() or fail(404, "not_found", "document not found")
            if _consent_version_of(cur, document_id) == CONSENT_VERSION:
                response.status_code = 200
                return {"consent_version": CONSENT_VERSION, "already_accepted": True}
            cur.execute("insert into public.upload_consents (owner_id, consent_version, text_sha256, statements) "
                        "values (%s, %s, %s, %s::jsonb) returning id, accepted_at",
                        (user.id, CONSENT_VERSION, CONSENT_SHA256, _json(stmts)))
            c = cur.fetchone()
            cur.execute("insert into public.document_consents (document_id, consent_id, owner_id) values (%s, %s, %s)",
                        (document_id, c["id"], user.id))
        log.info("terms re-accepted doc=%s", document_id)
        response.status_code = 201
        return {"consent_version": CONSENT_VERSION, "already_accepted": False, "accepted_at": _iso(c["accepted_at"])}

    @r.delete("/documents/{document_id}", status_code=204)
    def delete_document(document_id: uuid.UUID, user: User = Depends(current_user)):
        with db.service_tx() as cur:
            # checkpoints, jobs and analyses go with it (on delete cascade); a running job loses its lease row
            cur.execute("delete from public.documents where id = %s and owner_id = %s returning storage_path",
                        (document_id, user.id))
            row = cur.fetchone() or fail(404, "not_found", "document not found")
        _discard(row["storage_path"], "document deleted")
        log.info("document deleted doc=%s", document_id)
        return Response(status_code=204)

    @r.get("/jobs/{job_id}")
    def get_job(job_id: uuid.UUID, user: User = Depends(current_user)):
        with db.user_tx(user.id) as cur:
            cur.execute("select * from public.jobs where id = %s", (job_id,))
            job = cur.fetchone() or fail(404, "not_found", "job not found")
        return job_view(job, _provider_blocked_until())

    @r.post("/jobs/{job_id}/retry", status_code=202)
    def retry_job(job_id: uuid.UUID, user: User = Depends(current_user)):
        with db.service_tx() as cur:
            cur.execute("select * from public.jobs where id = %s and owner_id = %s for update", (job_id, user.id))
            job = cur.fetchone() or fail(404, "not_found", "job not found")
            if job["status"] not in ("failed", "partial"):
                fail(409, "not_retryable", f"a {job['status']} job cannot be retried")
            if _consent_version_of(cur, job["document_id"]) != CONSENT_VERSION:
                fail(409, "consent_outdated", "the processing terms changed; accept the updated terms for this "
                                              "document first")
            try:
                with cur.connection.transaction():
                    # a retry keeps the job's kind: a retried reprocess is still a reprocess (and resumes its pages)
                    cur.execute("insert into public.jobs (document_id, owner_id, kind, reprocess_of) "
                                "values (%s, %s, %s, %s) returning *",
                                (job["document_id"], user.id, job.get("kind", "extract"), job.get("reprocess_of")))
            except pg_errors.UniqueViolation:
                fail(409, "already_active", "this document already has an active job")
            return job_view(cur.fetchone())

    @r.post("/documents/{document_id}/reprocess", status_code=202)
    def reprocess_document(document_id: uuid.UUID, body: dict = Body(default={}),
                           user: User = Depends(current_user)):
        """Run the current pipeline again on the stored PDF of a COMPLETED document (Retry is for failed/partial
        jobs). Explicit confirmation required; the new analysis is added as a version only if it completes."""
        if not isinstance(body, dict) or body.get("confirm") is not True:
            fail(422, "confirmation_required", "reprocessing must be confirmed explicitly")
        with db.service_tx() as cur:
            # ownership via the owner filter (404 for others); the row lock serializes concurrent requests
            cur.execute("select d.*, c.consent_version, p.external_processing_allowed from public.documents d "
                        "join public.upload_consents c on c.id = d.consent_id "
                        "left join public.profiles p on p.user_id = d.owner_id "
                        "where d.id = %s and d.owner_id = %s for update of d", (document_id, user.id))
            doc = cur.fetchone() or fail(404, "not_found", "document not found")
            cur.execute("select status from public.jobs where document_id = %s order by created_at desc limit 1",
                        (document_id,))
            last = cur.fetchone()
            if last and last["status"] in ACTIVE:
                fail(409, "already_active", "this document already has an active job")
            cur.execute("select id from public.analyses where document_id = %s and is_final "
                        "order by created_at desc limit 1", (document_id,))
            base = cur.fetchone()
            if not base:
                fail(409, "not_reprocessable", "only a document with a completed analysis can be reprocessed; "
                                               "use Retry for a failed or incomplete job")
            if _consent_version_of(cur, document_id) != CONSENT_VERSION:
                fail(409, "consent_outdated", "the processing terms changed; accept the updated terms for this "
                                              "document first")
            if not doc["is_sample"] and not (settings.allow_external_uploads and doc["external_processing_allowed"]):
                fail(403, "external_processing_not_authorized",
                     "reprocessing uploaded policies is disabled until external processing is authorised")
            cur.execute("select count(*) as n from public.jobs where owner_id = %s and kind = 'reprocess' "
                        "and created_at > now() - interval '1 day'", (user.id,))
            if cur.fetchone()["n"] >= settings.max_reprocess_per_day:
                fail(429, "reprocess_limit", f"at most {settings.max_reprocess_per_day} reprocess runs per day")
            try:
                with cur.connection.transaction():
                    cur.execute("insert into public.jobs (document_id, owner_id, kind, reprocess_of) "
                                "values (%s, %s, 'reprocess', %s) returning *", (document_id, user.id, base["id"]))
            except pg_errors.UniqueViolation:
                fail(409, "already_active", "this document already has an active job")
            job = cur.fetchone()
        log.info("reprocess requested doc=%s job=%s", document_id, job["id"])
        return job_view(job)

    @r.get("/analyses/{analysis_id}")
    def get_analysis(analysis_id: uuid.UUID, user: User = Depends(current_user)):
        with db.user_tx(user.id) as cur:
            cur.execute("select * from public.analyses where id = %s", (analysis_id,))
            a = cur.fetchone() or fail(404, "not_found", "analysis not found")
        result = a["result"]
        withheld = None
        if not a["is_final"]:
            withheld = ("extraction is incomplete: commission rates are not shown because unread pages could "
                        "change or contradict them")
            result = {**result, "rating": None}          # already null in storage; belt and braces
            clar_record, questions = None, []
        else:
            cur_latest = None
            with db.user_tx(user.id) as cur:
                cur.execute("select questions, answers, created_at from public.clarifications where analysis_id = %s",
                            (analysis_id,))
                clar_record = cur.fetchone()
                cur.execute("select id from public.analyses where document_id = %s order by created_at desc limit 1",
                            (a["document_id"],))
                cur_latest = cur.fetchone()
            # questions are answerable only on the newest analysis of the document (history stays linear)
            latest = cur_latest and cur_latest["id"] == a["id"]
            questions = clarify.requested(result.get("rating")) if latest and a["outcome"] == "rated" else []
            if clar_record:
                clar_record = {"questions": clar_record["questions"], "answers": clar_record["answers"],
                               "created_at": _iso(clar_record["created_at"])}
        return {**analysis_summary(a), "rating_withheld": withheld, "result": result,
                "clarification_questions": questions, "clarification": clar_record}

    @r.post("/analyses/{analysis_id}/clarifications", status_code=201)
    def submit_clarification(analysis_id: uuid.UUID, body: dict = Body(...), user: User = Depends(current_user)):
        answers = body.get("answers") if isinstance(body, dict) else None
        with db.service_tx() as cur:
            # serialize submissions per document; ownership via the owner filter (404 for others)
            cur.execute("select d.id from public.documents d join public.analyses a on a.document_id = d.id "
                        "where a.id = %s and d.owner_id = %s for update of d", (analysis_id, user.id))
            if not cur.fetchone():
                fail(404, "not_found", "analysis not found")
            cur.execute("select * from public.analyses where id = %s", (analysis_id,))
            a = cur.fetchone()
            if not a["is_final"] or a["outcome"] != "rated":
                fail(409, "not_clarifiable", "only a final rating can be clarified; an incomplete extraction must be "
                                             "completed first")
            cur.execute("select id from public.analyses where document_id = %s order by created_at desc limit 1",
                        (a["document_id"],))
            if cur.fetchone()["id"] != a["id"]:
                fail(409, "stale_analysis", "a newer analysis exists for this document; clarify that one instead")
            try:
                new_result, normalized, asked = clarify.apply(a["result"], answers, user.email or "the user")
            except clarify.ClarificationError as e:
                fail(422, e.code, str(e))
            rating = new_result["rating"]
            od, tp = rating["od"], rating["tp"]
            try:
                with cur.connection.transaction():
                    cur.execute("""insert into public.analyses (job_id, document_id, owner_id, outcome, is_final,
                        rating_status, confidence, insurer_id, od_rate, tp_rate, od_applicability, tp_applicability,
                        result, engine_version, prompt_version, model, grid_bundle_sha256, source, parent_analysis_id)
                        values (null,%s,%s,'rated',true,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s,'clarification',%s)
                        returning *""",
                                (a["document_id"], a["owner_id"], rating["status"], rating["confidence"]["level"],
                                 rating["insurer_id"], od["rate_pct"], tp["rate_pct"], od["applicability"],
                                 tp["applicability"], json.dumps(new_result), rating["engine_version"],
                                 a["prompt_version"], a["model"], a["grid_bundle_sha256"], a["id"]))
                    new = cur.fetchone()
                    cur.execute("insert into public.clarifications (analysis_id, parent_analysis_id, document_id, "
                                "owner_id, questions, answers) values (%s,%s,%s,%s,%s::jsonb,%s::jsonb)",
                                (new["id"], a["id"], a["document_id"], a["owner_id"],
                                 json.dumps([q["question"] for q in asked]), json.dumps(normalized)))
            except pg_errors.UniqueViolation:
                fail(409, "already_clarified", "this analysis has already been clarified")
        log.info("clarification analysis=%s parent=%s", new["id"], analysis_id)
        return analysis_summary(new)

    def _provider_blocked_until():
        with db.service_tx() as cur:
            cur.execute("select max(blocked_until) as t from public.provider_quota where blocked_until > now()")
            return cur.fetchone()["t"]

    if isinstance(storage, LocalStorage):
        @app.get("/v1/files/{owner}/{name}")
        def local_file(owner: str, name: str, exp: int, sig: str):
            path = f"{owner}/{name}"
            try:
                ok = storage.verify(path, exp, sig)
            except StorageError:
                ok = False
            if not ok:
                fail(403, "link_expired", "this link is invalid or has expired")
            try:
                data = storage.get(path)
            except NotFound:
                fail(404, "not_found", "file not found")
            return Response(data, media_type="application/pdf",
                            headers={"Cache-Control": "no-store", "Content-Disposition": "inline"})

    app.include_router(r)
    return app


def _json(v) -> str:
    import json
    return json.dumps(v)


def _parse_ts(row: dict) -> dict:
    """row_to_json gives ISO strings: turn timestamp fields back into datetimes for the shared views."""
    out = dict(row)
    for k in ("created_at", "started_at", "finished_at", "resume_at", "next_attempt_at", "updated_at",
              "lease_expires_at"):
        if isinstance(out.get(k), str):
            out[k] = datetime.fromisoformat(out[k])
    return out
