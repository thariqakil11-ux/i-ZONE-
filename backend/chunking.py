"""Structure-aware parent-child chunking with table header-value preservation."""
from __future__ import annotations

import re
from typing import Any

from config import config


_HEADING_RE = re.compile(
    r"^(?:#{1,6}\s+.+|SECTION\s+\d+.*|CHAPTER\s+\d+.*|\d+(?:\.\d+)*\s+[A-Z].+)$"
)


def is_heading(line: str) -> bool:
    s = line.strip()
    if not s or len(s) > 100:
        return False
    if _HEADING_RE.match(s):
        return True
    return s.isupper() and 2 <= len(s.split()) <= 10


def _split_text_overlapping(text: str, max_len: int, overlap: int) -> list[str]:
    """Split prose into chunks of ~max_len with ~overlap, preferring sentence/word boundaries."""
    clean = text.strip()
    if not clean:
        return []
    if len(clean) <= max_len:
        return [clean]

    chunks: list[str] = []
    start = 0
    n = len(clean)
    step_min = max(80, max_len - overlap)

    while start < n:
        end = min(n, start + max_len)
        if end < n:
            # Prefer breaking at newline, sentence end, or space
            window = clean[start:end]
            break_pos = max(
                window.rfind("\n"),
                window.rfind(". "),
                window.rfind("? "),
                window.rfind("! "),
            )
            if break_pos > int(max_len * 0.45):
                end = start + break_pos + 1
            else:
                space_pos = window.rfind(" ")
                if space_pos > int(max_len * 0.5):
                    end = start + space_pos + 1

        piece = clean[start:end].strip()
        if piece:
            chunks.append(piece)

        if end >= n:
            break
        next_start = max(start + step_min, end - overlap)
        if next_start <= start:
            next_start = end
        start = next_start

    return chunks


def _parse_markdown_table_rows(md: str) -> tuple[list[str], list[list[str]]]:
    """Extract header row and data rows from a Markdown table."""
    lines = [ln.strip() for ln in md.splitlines() if ln.strip().startswith("|")]
    if len(lines) < 2:
        return [], []

    def split_row(ln: str) -> list[str]:
        parts = [c.strip() for c in ln.strip("|").split("|")]
        return parts

    headers = split_row(lines[0])
    data_rows: list[list[str]] = []
    for ln in lines[2:] if re.match(r"^\|[\s\-:|]+\|$", lines[1]) else lines[1:]:
        row = split_row(ln)
        if any(row):
            data_rows.append(row)
    return headers, data_rows


def _rows_to_kv_and_md(headers: list[str], rows: list[list[str]]) -> tuple[str, str]:
    col_count = max(len(headers), max((len(r) for r in rows), default=0))
    if col_count == 0:
        return "", ""
    norm_h = headers + [f"Col{i+1}" for i in range(len(headers), col_count)]
    md_lines = [
        "| " + " | ".join(norm_h) + " |",
        "| " + " | ".join("---" for _ in range(col_count)) + " |",
    ]
    kv_lines = []
    for r in rows:
        padded = r + [""] * (col_count - len(r))
        md_lines.append("| " + " | ".join(padded) + " |")
        pairs = [f"{norm_h[i]}: {padded[i]}" for i in range(col_count) if padded[i]]
        if pairs:
            kv_lines.append(" | ".join(pairs))
    return "\n".join(md_lines), "\n".join(kv_lines)


def _split_table_preserving_headers(
    md_content: str,
    kv_content: str,
    max_child_len: int,
) -> tuple[str, list[str]]:
    """
    Keep table intact as parent context, and produce child chunks that never split
    a row or lose header-value relationships.
    """
    headers, data_rows = _parse_markdown_table_rows(md_content)
    if not headers or not data_rows:
        combined = f"{md_content}\n\n{kv_content}".strip() if kv_content else md_content
        return combined, _split_text_overlapping(combined, max_child_len, overlap=40)

    full_md, full_kv = _rows_to_kv_and_md(headers, data_rows)
    parent_text = f"{full_md}\n\n{full_kv}".strip() if full_kv else full_md

    if len(parent_text) <= max_child_len:
        return parent_text, [parent_text]

    # Group whole rows into child chunks, repeating headers for every group
    child_chunks: list[str] = []
    row_group: list[list[str]] = []
    for row in data_rows:
        candidate = row_group + [row]
        cand_md, cand_kv = _rows_to_kv_and_md(headers, candidate)
        cand_text = f"{cand_md}\n\n{cand_kv}".strip() if cand_kv else cand_md
        if row_group and len(cand_text) > max_child_len:
            g_md, g_kv = _rows_to_kv_and_md(headers, row_group)
            child_chunks.append(f"{g_md}\n\n{g_kv}".strip() if g_kv else g_md)
            row_group = [row]
        else:
            row_group = candidate

    if row_group:
        g_md, g_kv = _rows_to_kv_and_md(headers, row_group)
        child_chunks.append(f"{g_md}\n\n{g_kv}".strip() if g_kv else g_md)

    return parent_text, child_chunks


def build_parent_child_chunks(
    document_id: str,
    pages: list[dict[str, Any]],
    parent_size: int | None = None,
    child_size: int | None = None,
    child_overlap: int | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Build structure-aware parent sections (~1500 chars) and overlapping child chunks (~480 chars).
    Returns (parents, children).
    """
    p_size = parent_size or config.parent_chunk_size
    c_size = child_size or config.child_chunk_size
    c_overlap = child_overlap if child_overlap is not None else config.child_chunk_overlap

    parents: list[dict[str, Any]] = []
    children: list[dict[str, Any]] = []
    parent_idx = 0
    child_idx = 0
    current_section = "General"

    def emit_parent(
        page_num: int,
        unit_label: str,
        section: str,
        has_table: bool,
        parent_text: str,
        child_texts: list[str],
        table_headers: list[str] | None = None,
    ) -> None:
        nonlocal parent_idx, child_idx
        clean_parent = parent_text.strip()
        if not clean_parent:
            return
        parent_idx += 1
        pid = f"{document_id}_p{parent_idx}"
        parents.append({
            "parent_id": pid,
            "document_id": document_id,
            "page": page_num,
            "unit_label": unit_label,
            "section": section,
            "has_table": has_table,
            "text": clean_parent,
        })
        for ct in child_texts:
            clean_child = ct.strip()
            if not clean_child:
                continue
            child_idx += 1
            children.append({
                "chunk_id": f"{document_id}_c{child_idx}",
                "chunk_index": child_idx,
                "parent_id": pid,
                "document_id": document_id,
                "page": page_num,
                "unit_label": unit_label,
                "section": section,
                "has_table": has_table,
                "table_headers": table_headers or [],
                "text": clean_child,
                "parent_text": clean_parent,
            })

    for page in pages:
        page_num = int(page.get("page", 1))
        unit_label = str(page.get("unit_label") or f"Page {page_num}")
        segments = page.get("segments") or [{"type": "text", "content": page.get("text", "")}]

        prose_buf = ""

        def flush_prose() -> None:
            nonlocal prose_buf
            txt = prose_buf.strip()
            prose_buf = ""
            if not txt:
                return
            c_texts = _split_text_overlapping(txt, c_size, c_overlap)
            emit_parent(page_num, unit_label, current_section, False, txt, c_texts)

        for seg in segments:
            seg_type = seg.get("type", "text")
            content = str(seg.get("content") or "").strip()
            if not content:
                continue
            if seg.get("section"):
                current_section = str(seg["section"]).strip()[:100]

            if seg_type == "table":
                flush_prose()
                kv = str(seg.get("table_kv_text") or "").strip()
                headers, _ = _parse_markdown_table_rows(content)
                p_text, c_texts = _split_table_preserving_headers(content, kv, c_size)
                emit_parent(
                    page_num,
                    unit_label,
                    current_section,
                    True,
                    p_text,
                    c_texts,
                    table_headers=headers,
                )
                continue

            for line in content.split("\n"):
                if is_heading(line):
                    if len(prose_buf) > 200:
                        flush_prose()
                    current_section = line.strip().lstrip("#").strip()[:100]

                if len(prose_buf) + len(line) + 1 > p_size:
                    flush_prose()
                    if len(line) > p_size:
                        for piece in _split_text_overlapping(line, p_size, c_overlap):
                            c_texts = _split_text_overlapping(piece, c_size, c_overlap)
                            emit_parent(page_num, unit_label, current_section, False, piece, c_texts)
                        continue
                prose_buf = f"{prose_buf}\n{line}" if prose_buf else line

        flush_prose()

    return parents, children
