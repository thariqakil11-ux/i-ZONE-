"""Ingestion pipeline, validation, lifecycle tracking, and serialized background worker."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import queue
import threading
import uuid
from datetime import datetime

from chunking import build_parent_child_chunks
from config import config
from db import db_session
from ingestion.models import IngestionStatus, ValidationResult
from ingestion.parsers import get_supported_extensions, parse_document
from utils import create_document_index, delete_document_files

logger = logging.getLogger("izone.ingestion")


def _safe_filename(filename: str) -> str:
    base = os.path.basename(filename or "upload").strip()
    return base.replace("\x00", "") or "upload"


def validate_upload_bytes(
    filename: str,
    content: bytes,
    db_path: str | None = None,
) -> ValidationResult:
    """Validate file extension, size, non-emptiness, and check for duplicate SHA-256."""
    safe_name = _safe_filename(filename)
    ext = os.path.splitext(safe_name)[1].lower()
    supported = get_supported_extensions()

    if not ext or ext not in supported:
        return ValidationResult(
            valid=False,
            filename=safe_name,
            file_type=ext.lstrip(".") or "unknown",
            file_size=len(content),
            error=(
                f"Unsupported file format '{ext or 'none'}'. "
                f"Supported formats: {', '.join(supported)}"
            ),
        )

    if len(content) == 0:
        return ValidationResult(
            valid=False,
            filename=safe_name,
            file_type=ext.lstrip("."),
            file_size=0,
            error=f"File '{safe_name}' is empty (0 bytes).",
        )

    if len(content) > config.max_file_size_bytes:
        max_mb = config.max_file_size_bytes // (1024 * 1024)
        return ValidationResult(
            valid=False,
            filename=safe_name,
            file_type=ext.lstrip("."),
            file_size=len(content),
            error=f"File '{safe_name}' exceeds maximum size limit of {max_mb} MB.",
        )

    file_hash = hashlib.sha256(content).hexdigest()
    duplicate_of: str | None = None
    if db_path:
        with db_session(db_path) as con:
            row = con.execute(
                "SELECT document_id FROM documents WHERE file_hash=? AND status='Ready' LIMIT 1",
                (file_hash,),
            ).fetchone()
            if row:
                duplicate_of = row[0]

    return ValidationResult(
        valid=True,
        filename=safe_name,
        file_type=ext.lstrip("."),
        file_size=len(content),
        file_hash=file_hash,
        is_duplicate=duplicate_of is not None,
        duplicate_of=duplicate_of,
    )


def _update_lifecycle(
    db_path: str,
    document_id: str,
    job_id: str,
    status: IngestionStatus,
    progress: int,
    error_message: str = "",
    completed: bool = False,
) -> None:
    now = datetime.now().isoformat()
    with db_session(db_path) as con:
        con.execute(
            "UPDATE documents SET status=?, error_message=?, updated_at=? WHERE document_id=?",
            (status.value, error_message, now, document_id),
        )
        if completed:
            con.execute(
                "UPDATE ingestion_jobs SET status=?, progress=?, error_message=?, completed_at=? WHERE job_id=?",
                (status.value, progress, error_message, now, job_id),
            )
        else:
            con.execute(
                "UPDATE ingestion_jobs SET status=?, progress=?, error_message=? WHERE job_id=?",
                (status.value, progress, error_message, job_id),
            )


def create_pending_document(
    db_path: str,
    filename: str,
    content: bytes,
    validation: ValidationResult,
    metadata: dict | None = None,
) -> tuple[str, str, str]:
    """Persist initial Uploaded document record, job record, and source file on disk."""
    document_id = f"doc_{uuid.uuid4().hex[:12]}"
    job_id = f"job_{uuid.uuid4().hex[:12]}"
    now = datetime.now().isoformat()

    os.makedirs(config.upload_dir, exist_ok=True)
    stored_path = os.path.join(config.upload_dir, f"{document_id}_{validation.filename}")
    with open(stored_path, "wb") as f:
        f.write(content)

    meta_json = json.dumps(metadata or {})
    with db_session(db_path) as con:
        con.execute(
            """
            INSERT INTO documents (
                document_id, filename, created_at, total_chunks, total_batches,
                embedding_dim, batch_summaries, final_report, metadata_json,
                file_type, file_size, page_count, text_length,
                embedding_model, status, error_message, updated_at, file_hash, stored_path
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                document_id,
                validation.filename,
                now,
                0,
                0,
                0,
                "[]",
                "",
                meta_json,
                validation.file_type,
                validation.file_size,
                0,
                0,
                config.embedding_model,
                IngestionStatus.UPLOADED.value,
                "",
                now,
                validation.file_hash,
                stored_path,
            ),
        )
        con.execute(
            """
            INSERT INTO ingestion_jobs (job_id, document_id, status, progress, error_message, started_at, completed_at)
            VALUES (?,?,?,?,?,?,?)
            """,
            (job_id, document_id, IngestionStatus.UPLOADED.value, 5, "", now, ""),
        )

    return document_id, job_id, stored_path


def run_ingestion_sync(
    document_id: str,
    job_id: str,
    file_path: str,
    db_path: str,
) -> dict:
    """
    Execute the full ingestion pipeline synchronously:
    Uploaded -> Extracting -> Chunking -> Embedding -> Indexing -> Ready (or Failed).
    """
    try:
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Source file not found: {file_path}")

        # 1. Extracting
        _update_lifecycle(db_path, document_id, job_id, IngestionStatus.EXTRACTING, 20)
        parsed = parse_document(file_path)
        if not parsed.pages or parsed.text_length < 10:
            raise ValueError(
                "Text extraction produced insufficient readable content (empty or unreadable file)."
            )

        # 2. Parent-Child Chunking
        _update_lifecycle(db_path, document_id, job_id, IngestionStatus.CHUNKING, 45)
        _, structured_chunks = build_parent_child_chunks(
            document_id,
            parsed.pages,
            parent_size=config.parent_chunk_size,
            child_size=config.child_chunk_size,
            child_overlap=config.child_chunk_overlap,
        )
        if not structured_chunks:
            raise ValueError("Chunking produced zero chunks.")

        # 3. Embedding & Indexing
        _update_lifecycle(db_path, document_id, job_id, IngestionStatus.EMBEDDING, 65)
        _update_lifecycle(db_path, document_id, job_id, IngestionStatus.INDEXING, 85)
        chunk_count, dim = create_document_index(document_id, structured_chunks)
        if chunk_count <= 0 or dim <= 0:
            raise RuntimeError("Index creation failed to produce valid vectors.")

        # 4. Ready (only after indexes are persisted)
        now = datetime.now().isoformat()
        with db_session(db_path) as con:
            con.execute(
                """
                UPDATE documents
                SET total_chunks=?, embedding_dim=?, page_count=?, text_length=?,
                    file_type=?, embedding_model=?, status=?, error_message=?, updated_at=?
                WHERE document_id=?
                """,
                (
                    chunk_count,
                    dim,
                    parsed.page_count,
                    parsed.text_length,
                    parsed.file_type,
                    config.embedding_model,
                    IngestionStatus.READY.value,
                    "",
                    now,
                    document_id,
                ),
            )
            con.execute(
                "UPDATE ingestion_jobs SET status=?, progress=?, error_message=?, completed_at=? WHERE job_id=?",
                (IngestionStatus.READY.value, 100, "", now, job_id),
            )

        logger.info(
            "Ingested %s (%s): %d units, %d chunks, dim=%d",
            document_id,
            parsed.file_type,
            parsed.page_count,
            chunk_count,
            dim,
        )
        return {
            "document_id": document_id,
            "job_id": job_id,
            "status": IngestionStatus.READY.value,
            "chunks": chunk_count,
            "page_count": parsed.page_count,
            "text_length": parsed.text_length,
            "embedding_dim": dim,
            "file_type": parsed.file_type,
        }
    except Exception as exc:
        logger.exception("Ingestion failed for %s: %s", document_id, exc)
        _update_lifecycle(
            db_path,
            document_id,
            job_id,
            IngestionStatus.FAILED,
            0,
            error_message=str(exc),
            completed=True,
        )
        return {
            "document_id": document_id,
            "job_id": job_id,
            "status": IngestionStatus.FAILED.value,
            "error": str(exc),
        }


class _IngestionWorker:
    """Single-worker background queue to serialize Ollama embedding calls on 8 GB RAM."""

    def __init__(self) -> None:
        self._queue: queue.Queue[tuple[str, str, str, str]] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def _ensure_started(self) -> None:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._run_loop, name="izone-ingestion-worker", daemon=True
                )
                self._thread.start()

    def _run_loop(self) -> None:
        while True:
            document_id, job_id, file_path, db_path = self._queue.get()
            try:
                run_ingestion_sync(document_id, job_id, file_path, db_path)
            finally:
                self._queue.task_done()

    def enqueue(self, document_id: str, job_id: str, file_path: str, db_path: str) -> None:
        self._ensure_started()
        self._queue.put((document_id, job_id, file_path, db_path))


ingestion_worker = _IngestionWorker()


def get_document_status(document_id: str, db_path: str) -> dict | None:
    """Fetch document lifecycle status and latest ingestion job progress."""
    with db_session(db_path) as con:
        doc = con.execute(
            """
            SELECT document_id, filename, status, error_message, total_chunks, page_count,
                   text_length, file_type, file_size, embedding_model, created_at, updated_at
            FROM documents WHERE document_id=?
            """,
            (document_id,),
        ).fetchone()
        if not doc:
            return None

        job = con.execute(
            """
            SELECT job_id, status, progress, error_message, started_at, completed_at
            FROM ingestion_jobs WHERE document_id=?
            ORDER BY started_at DESC LIMIT 1
            """,
            (document_id,),
        ).fetchone()

    return {
        "document_id": doc[0],
        "filename": doc[1],
        "status": doc[2] or IngestionStatus.READY.value,
        "error_message": doc[3] or "",
        "total_chunks": doc[4],
        "page_count": doc[5] or 0,
        "text_length": doc[6] or 0,
        "file_type": doc[7] or "pdf",
        "file_size": doc[8] or 0,
        "embedding_model": doc[9] or config.embedding_model,
        "created_at": doc[10],
        "updated_at": doc[11] or doc[10],
        "job": {
            "job_id": job[0],
            "status": job[1],
            "progress": job[2],
            "error_message": job[3] or "",
            "started_at": job[4],
            "completed_at": job[5] or "",
        }
        if job
        else None,
    }


def schedule_reprocess(document_id: str, db_path: str) -> tuple[bool, dict]:
    """Queue an existing document for reprocessing from its stored source file."""
    with db_session(db_path) as con:
        row = con.execute(
            "SELECT filename, stored_path FROM documents WHERE document_id=?",
            (document_id,),
        ).fetchone()
        if not row:
            return False, {"error": "Document not found."}
        filename, stored_path = row[0], row[1] or ""
        if not stored_path or not os.path.exists(stored_path):
            return False, {
                "error": (
                    f"Original uploaded file for '{filename}' is not stored on disk "
                    "(legacy document). Please re-upload the file to reprocess."
                )
            }

        job_id = f"job_{uuid.uuid4().hex[:12]}"
        now = datetime.now().isoformat()
        con.execute(
            "UPDATE documents SET status=?, error_message='', updated_at=? WHERE document_id=?",
            (IngestionStatus.UPLOADED.value, now, document_id),
        )
        con.execute(
            """
            INSERT INTO ingestion_jobs (job_id, document_id, status, progress, error_message, started_at, completed_at)
            VALUES (?,?,?,?,?,?,?)
            """,
            (job_id, document_id, IngestionStatus.UPLOADED.value, 5, "", now, ""),
        )

    ingestion_worker.enqueue(document_id, job_id, stored_path, db_path)
    return True, {
        "document_id": document_id,
        "job_id": job_id,
        "status": IngestionStatus.UPLOADED.value,
        "message": "Document queued for reprocessing.",
    }


def delete_document_complete(document_id: str, db_path: str) -> bool:
    """Delete document record, collection links, ingestion jobs, stored file, and vector indexes."""
    stored_path = ""
    with db_session(db_path) as con:
        row = con.execute(
            "SELECT stored_path FROM documents WHERE document_id=?",
            (document_id,),
        ).fetchone()
        if not row:
            return False
        stored_path = row[0] or ""
        con.execute("DELETE FROM collection_documents WHERE document_id=?", (document_id,))
        con.execute("DELETE FROM ingestion_jobs WHERE document_id=?", (document_id,))
        con.execute("DELETE FROM documents WHERE document_id=?", (document_id,))

    delete_document_files(document_id)
    if stored_path and os.path.exists(stored_path):
        try:
            os.remove(stored_path)
        except OSError:
            pass
    return True
