"""SQLite database initialization and safe additive migrations for iZone."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Iterator


def get_connection(db_path: str) -> sqlite3.Connection:
    con = sqlite3.connect(db_path, check_same_thread=False)
    con.execute("PRAGMA foreign_keys = ON")
    return con


@contextmanager
def db_session(db_path: str) -> Iterator[sqlite3.Connection]:
    con = get_connection(db_path)
    try:
        yield con
        con.commit()
    finally:
        con.close()


def _add_column_if_missing(con: sqlite3.Connection, table: str, column_def: str) -> None:
    col_name = column_def.split()[0]
    existing = {
        row[1]
        for row in con.execute(f"PRAGMA table_info({table})").fetchall()
    }
    if col_name not in existing:
        con.execute(f"ALTER TABLE {table} ADD COLUMN {column_def}")


def init_database(db_path: str) -> None:
    """Create core tables if absent and apply safe additive migrations."""
    with db_session(db_path) as con:
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS history (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                filename        TEXT,
                timestamp       TEXT,
                total_batches   INTEGER,
                total_chunks    INTEGER,
                batch_summaries TEXT,
                final_report    TEXT
            )
            """
        )
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS documents (
                document_id           TEXT PRIMARY KEY,
                filename              TEXT NOT NULL,
                created_at            TEXT NOT NULL,
                total_chunks          INTEGER NOT NULL DEFAULT 0,
                total_batches         INTEGER DEFAULT 0,
                embedding_dim         INTEGER DEFAULT 0,
                batch_summaries       TEXT DEFAULT '[]',
                final_report          TEXT DEFAULT '',
                structured_extraction TEXT DEFAULT '',
                knowledge_graph       TEXT DEFAULT '',
                metadata_json         TEXT DEFAULT '{}',
                file_type             TEXT DEFAULT 'pdf',
                file_size             INTEGER DEFAULT 0,
                page_count            INTEGER DEFAULT 0,
                text_length           INTEGER DEFAULT 0,
                embedding_model       TEXT DEFAULT 'nomic-embed-text',
                status                TEXT DEFAULT 'Ready',
                error_message         TEXT DEFAULT '',
                updated_at            TEXT DEFAULT '',
                file_hash             TEXT DEFAULT '',
                stored_path           TEXT DEFAULT ''
            )
            """
        )

        # Safe additive migrations for existing databases
        for col_def in (
            "structured_extraction TEXT DEFAULT ''",
            "knowledge_graph TEXT DEFAULT ''",
            "metadata_json TEXT DEFAULT '{}'",
            "file_type TEXT DEFAULT 'pdf'",
            "file_size INTEGER DEFAULT 0",
            "page_count INTEGER DEFAULT 0",
            "text_length INTEGER DEFAULT 0",
            "embedding_model TEXT DEFAULT 'nomic-embed-text'",
            "status TEXT DEFAULT 'Ready'",
            "error_message TEXT DEFAULT ''",
            "updated_at TEXT DEFAULT ''",
            "file_hash TEXT DEFAULT ''",
            "stored_path TEXT DEFAULT ''",
        ):
            _add_column_if_missing(con, "documents", col_def)

        con.execute(
            """
            CREATE TABLE IF NOT EXISTS collections (
                collection_id TEXT PRIMARY KEY,
                name          TEXT NOT NULL,
                description   TEXT DEFAULT '',
                workspace     TEXT DEFAULT 'Default',
                created_at    TEXT NOT NULL
            )
            """
        )
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS collection_documents (
                collection_id TEXT NOT NULL,
                document_id   TEXT NOT NULL,
                added_at      TEXT NOT NULL,
                PRIMARY KEY (collection_id, document_id)
            )
            """
        )
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS ingestion_jobs (
                job_id        TEXT PRIMARY KEY,
                document_id   TEXT NOT NULL,
                status        TEXT NOT NULL,
                progress      INTEGER DEFAULT 0,
                error_message TEXT DEFAULT '',
                started_at    TEXT NOT NULL,
                completed_at  TEXT DEFAULT '',
                FOREIGN KEY (document_id) REFERENCES documents(document_id) ON DELETE CASCADE
            )
            """
        )
        con.execute(
            "CREATE INDEX IF NOT EXISTS idx_ingestion_jobs_doc ON ingestion_jobs(document_id)"
        )
        con.execute(
            "CREATE INDEX IF NOT EXISTS idx_documents_hash ON documents(file_hash)"
        )
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS conversations (
                conversation_id     TEXT PRIMARY KEY,
                title               TEXT NOT NULL,
                scope_type          TEXT NOT NULL DEFAULT 'single',
                scope_collection_id TEXT DEFAULT '',
                scope_document_ids  TEXT NOT NULL DEFAULT '[]',
                created_at          TEXT NOT NULL,
                updated_at          TEXT NOT NULL
            )
            """
        )
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                message_id            TEXT PRIMARY KEY,
                conversation_id       TEXT NOT NULL,
                role                  TEXT NOT NULL,
                content               TEXT NOT NULL,
                insufficient_evidence INTEGER DEFAULT 0,
                confidence            TEXT DEFAULT '',
                model_name            TEXT DEFAULT '',
                latency_ms            INTEGER DEFAULT 0,
                created_at            TEXT NOT NULL,
                FOREIGN KEY (conversation_id) REFERENCES conversations(conversation_id) ON DELETE CASCADE
            )
            """
        )
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS message_citations (
                citation_id TEXT PRIMARY KEY,
                message_id  TEXT NOT NULL,
                document_id TEXT NOT NULL,
                filename    TEXT NOT NULL,
                page        INTEGER DEFAULT 1,
                unit_label  TEXT DEFAULT '',
                section     TEXT DEFAULT '',
                chunk_id    TEXT NOT NULL,
                snippet     TEXT NOT NULL,
                score       REAL DEFAULT 0.0,
                FOREIGN KEY (message_id) REFERENCES messages(message_id) ON DELETE CASCADE
            )
            """
        )
        con.execute(
            "CREATE INDEX IF NOT EXISTS idx_messages_conv_time ON messages(conversation_id, created_at)"
        )
        con.execute(
            "CREATE INDEX IF NOT EXISTS idx_citations_msg ON message_citations(message_id)"
        )
