"""Centralized configuration for iZone backend."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class AppConfig:
    """Application, ingestion, and RAG configuration loaded from environment variables."""

    ollama_base_url: str = field(
        default_factory=lambda: os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    )
    ollama_model: str = field(
        default_factory=lambda: os.getenv("OLLAMA_MODEL", "gemma3:1b")
    )
    embedding_model: str = field(
        default_factory=lambda: os.getenv("EMBEDDING_MODEL", "nomic-embed-text")
    )
    data_dir: str = field(
        default_factory=lambda: os.getenv(
            "DATA_DIR", os.path.join(os.path.dirname(__file__), "data")
        )
    )
    db_path: str = field(
        default_factory=lambda: os.getenv(
            "DB_PATH", os.path.join(os.path.dirname(__file__), "analysis_history.db")
        )
    )
    max_file_size_bytes: int = field(
        default_factory=lambda: int(os.getenv("MAX_FILE_SIZE_MB", "50")) * 1024 * 1024
    )
    supported_extensions: tuple[str, ...] = (
        ".pdf",
        ".docx",
        ".txt",
        ".md",
        ".markdown",
        ".csv",
        ".xlsx",
        ".pptx",
    )

    # Chunking defaults (used in Phase 2 parent-child chunking)
    parent_chunk_size: int = int(os.getenv("PARENT_CHUNK_SIZE", "1500"))
    child_chunk_size: int = int(os.getenv("CHILD_CHUNK_SIZE", "480"))
    child_chunk_overlap: int = int(os.getenv("CHILD_CHUNK_OVERLAP", "80"))

    # RAM & Latency Optimization (tuned for 8 GB RAM CPU-only hosts)
    max_cached_doc_indexes: int = int(os.getenv("MAX_CACHED_DOC_INDEXES", "6"))
    max_cached_query_embeddings: int = int(os.getenv("MAX_CACHED_QUERY_EMBEDDINGS", "32"))
    low_ram_mode: bool = field(
        default_factory=lambda: os.getenv("LOW_RAM_MODE", "false").lower() == "true"
    )
    ollama_chat_keep_alive: str = field(
        default_factory=lambda: os.getenv("OLLAMA_CHAT_KEEP_ALIVE", "45s")
    )
    ollama_embed_keep_alive: str = field(
        default_factory=lambda: os.getenv("OLLAMA_EMBED_KEEP_ALIVE", "10s")
    )

    @property
    def index_dir(self) -> str:
        return os.path.join(self.data_dir, "indexes")

    @property
    def chunks_dir(self) -> str:
        return os.path.join(self.data_dir, "chunks")

    @property
    def bm25_dir(self) -> str:
        return os.path.join(self.data_dir, "bm25")

    @property
    def upload_dir(self) -> str:
        return os.path.join(self.data_dir, "uploads")

    def ensure_dirs(self) -> None:
        for path in (
            self.data_dir,
            self.index_dir,
            self.chunks_dir,
            self.bm25_dir,
            self.upload_dir,
        ):
            os.makedirs(path, exist_ok=True)


config = AppConfig()
config.ensure_dirs()
