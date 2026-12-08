"""Data models for document ingestion and lifecycle tracking."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class IngestionStatus(str, Enum):
    UPLOADED = "Uploaded"
    EXTRACTING = "Extracting"
    CHUNKING = "Chunking"
    EMBEDDING = "Embedding"
    INDEXING = "Indexing"
    READY = "Ready"
    FAILED = "Failed"


@dataclass
class ParsedSegment:
    """A logical content segment (prose or table) within a document unit."""

    type: str  # "text" or "table"
    content: str
    section: str = "General"
    table_headers: list[str] = field(default_factory=list)
    table_kv_text: str = ""


@dataclass
class ParsedUnit:
    """A page, slide, sheet, or logical section extracted from a document."""

    page: int
    text: str
    segments: list[dict[str, Any]] = field(default_factory=list)
    unit_label: str = ""
    ocr: bool = False


@dataclass
class ParsedDocument:
    """Normalized result of parsing any supported document format."""

    file_type: str
    page_count: int
    pages: list[dict[str, Any]]
    text_length: int
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ValidationResult:
    """Result of validating an uploaded file before ingestion."""

    valid: bool
    filename: str
    file_type: str
    file_size: int
    file_hash: str = ""
    error: str = ""
    is_duplicate: bool = False
    duplicate_of: str | None = None
