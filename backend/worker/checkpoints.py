"""Extraction checkpoints in Postgres: same load/save interface as extraction.pipeline.FileCheckpoints.
Each save commits immediately, so finished tasks survive a crash or a quota stop."""
from __future__ import annotations


import os
from pathlib import Path


class DbCheckpoints:
    def __init__(self, db, document_id, namespace: str = ""):
        # a reprocess job uses its own namespace: the current pipeline runs afresh instead of reusing the finished
        # tasks of the earlier extraction (which stay untouched), while a retry of that reprocess still resumes
        self.db, self.document_id, self.namespace = db, document_id, namespace

    def load(self, key: str) -> str | None:
        with self.db.service_tx() as cur:
            cur.execute("select payload from public.extraction_checkpoints where document_id = %s and key = %s",
                        (self.document_id, self.namespace + key))
            row = cur.fetchone()
        if row:
            return row["payload"]
        # replay mode: read-only fallback to the saved checkpoint files of the CLI live runs (same key format)
        fallback = os.environ.get("RATER_CHECKPOINT_FALLBACK_DIR")
        if fallback:
            f = Path(fallback) / f"{key}.json"
            if f.exists():
                return f.read_text(encoding="utf-8")
        return None

    def save(self, key: str, text: str) -> None:
        with self.db.service_tx() as cur:
            cur.execute("insert into public.extraction_checkpoints (document_id, key, payload) values (%s, %s, %s) "
                        "on conflict (document_id, key) do update set payload = excluded.payload",
                        (self.document_id, self.namespace + key, text))
