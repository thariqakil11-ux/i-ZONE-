"""Content normalization utilities for extracted document text and tables."""
from __future__ import annotations

import re
import unicodedata


_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_MULTI_BLANK_RE = re.compile(r"\n{3,}")
_TRAILING_SPACE_RE = re.compile(r"[ \t]+$", re.MULTILINE)


def normalize_text(text: str) -> str:
    """Normalize unicode, strip control characters, and collapse excessive whitespace."""
    if not text:
        return ""
    cleaned = unicodedata.normalize("NFKC", text)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _CONTROL_CHARS_RE.sub("", cleaned)
    cleaned = _TRAILING_SPACE_RE.sub("", cleaned)
    cleaned = _MULTI_BLANK_RE.sub("\n\n", cleaned)
    return cleaned.strip()


def format_table_markdown_and_kv(rows: list[list[str]]) -> tuple[str, str]:
    """
    Convert a 2D table into:
    1) Markdown table (original visual structure)
    2) Header-value row text (retrieval-friendly representation)
    """
    if not rows:
        return "", ""

    cleaned = [
        [re.sub(r"\s+", " ", str(cell or "")).strip() for cell in row]
        for row in rows
    ]
    cleaned = [row for row in cleaned if any(row)]
    if not cleaned:
        return "", ""

    col_count = max(len(r) for r in cleaned)
    norm = [r + [""] * (col_count - len(r)) for r in cleaned]

    headers = norm[0]
    header_line = "| " + " | ".join(headers) + " |"
    sep_line = "| " + " | ".join("---" for _ in range(col_count)) + " |"
    body_lines = ["| " + " | ".join(r) + " |" for r in norm[1:]]
    md = "\n".join([header_line, sep_line] + body_lines)

    kv_lines: list[str] = []
    for row in norm[1:]:
        pairs = []
        for idx, val in enumerate(row):
            h = headers[idx] if idx < len(headers) and headers[idx] else f"Column {idx + 1}"
            if val:
                pairs.append(f"{h}: {val}")
        if pairs:
            kv_lines.append(" | ".join(pairs))

    return md, "\n".join(kv_lines)
