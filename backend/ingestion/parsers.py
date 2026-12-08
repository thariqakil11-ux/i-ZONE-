"""Modular, extensible document parsers for all supported file formats."""
from __future__ import annotations

import csv
import os
import re
from typing import Callable

import openpyxl
from docx import Document as DocxDocument
from pptx import Presentation

from ingestion.models import ParsedDocument
from ingestion.normalizer import format_table_markdown_and_kv, normalize_text
from utils import extract_pages

ParserFn = Callable[[str], ParsedDocument]
_PARSER_REGISTRY: dict[str, ParserFn] = {}


def register_parser(*extensions: str) -> Callable[[ParserFn], ParserFn]:
    """Decorator to register a parser function for one or more file extensions."""

    def decorator(fn: ParserFn) -> ParserFn:
        for ext in extensions:
            _PARSER_REGISTRY[ext.lower()] = fn
        return fn

    return decorator


def get_supported_extensions() -> tuple[str, ...]:
    return tuple(sorted(_PARSER_REGISTRY.keys()))


def get_parser(extension: str) -> ParserFn | None:
    return _PARSER_REGISTRY.get(extension.lower())


def parse_document(file_path: str, file_type: str | None = None) -> ParsedDocument:
    """Parse a document using the registered parser for its extension."""
    ext = (file_type or os.path.splitext(file_path)[1]).lower()
    if not ext.startswith("."):
        ext = f".{ext}"
    parser = get_parser(ext)
    if parser is None:
        supported = ", ".join(get_supported_extensions())
        raise ValueError(
            f"Unsupported file format '{ext}'. Supported formats: {supported}"
        )
    return parser(file_path)


def _read_text_with_fallback(file_path: str) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            with open(file_path, "r", encoding=enc) as f:
                return f.read()
        except UnicodeDecodeError:
            continue
    with open(file_path, "rb") as f:
        return f.read().decode("utf-8", errors="replace")


@register_parser(".pdf")
def parse_pdf(file_path: str) -> ParsedDocument:
    """Extract PDF pages, tables, multi-column text, and OCR fallback via PyMuPDF + RapidOCR."""
    raw_pages = extract_pages(file_path)
    pages = []
    for p in raw_pages:
        norm_text = normalize_text(p.get("text", ""))
        segments = []
        for seg in p.get("segments") or []:
            seg_content = normalize_text(seg.get("content", ""))
            if seg_content:
                segments.append({
                    "type": seg.get("type", "text"),
                    "content": seg_content,
                    "section": seg.get("section", "General"),
                })
        if norm_text:
            pages.append({
                "page": int(p.get("page", len(pages) + 1)),
                "unit_label": f"Page {p.get('page', len(pages) + 1)}",
                "text": norm_text,
                "segments": segments or [{"type": "text", "content": norm_text}],
                "ocr": bool(p.get("ocr", False)),
            })

    total_len = sum(len(p["text"]) for p in pages)
    return ParsedDocument(
        file_type="pdf",
        page_count=len(pages),
        pages=pages,
        text_length=total_len,
    )


@register_parser(".docx")
def parse_docx(file_path: str) -> ParsedDocument:
    """Extract paragraphs, headings, and tables from Word (.docx) documents."""
    doc = DocxDocument(file_path)
    from docx.oxml.table import CT_Tbl
    from docx.oxml.text.paragraph import CT_P
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    segments: list[dict] = []
    current_section = "General"
    text_buffer: list[str] = []

    def flush_text() -> None:
        if text_buffer:
            joined = normalize_text("\n".join(text_buffer))
            if joined:
                segments.append({
                    "type": "text",
                    "content": joined,
                    "section": current_section,
                })
            text_buffer.clear()

    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            para = Paragraph(child, doc)
            txt = normalize_text(para.text)
            if not txt:
                continue
            style_name = (para.style.name or "") if para.style else ""
            if style_name.lower().startswith("heading"):
                flush_text()
                current_section = txt[:90]
                text_buffer.append(f"## {txt}")
            else:
                text_buffer.append(txt)
        elif isinstance(child, CT_Tbl):
            flush_text()
            tbl = Table(child, doc)
            rows = [[cell.text for cell in row.cells] for row in tbl.rows]
            md, kv = format_table_markdown_and_kv(rows)
            if md:
                segments.append({
                    "type": "table",
                    "content": md,
                    "table_kv_text": kv,
                    "section": current_section,
                })

    flush_text()

    # Group into logical ~3,000-char pages/sections for consistent citation units
    pages: list[dict] = []
    curr_segs: list[dict] = []
    curr_len = 0
    for seg in segments:
        seg_len = len(seg["content"])
        if curr_segs and curr_len + seg_len > 3000:
            full = "\n\n".join(s["content"] for s in curr_segs)
            pages.append({
                "page": len(pages) + 1,
                "unit_label": f"Section {len(pages) + 1}",
                "text": full,
                "segments": curr_segs,
                "ocr": False,
            })
            curr_segs = []
            curr_len = 0
        curr_segs.append(seg)
        curr_len += seg_len

    if curr_segs:
        full = "\n\n".join(s["content"] for s in curr_segs)
        pages.append({
            "page": len(pages) + 1,
            "unit_label": f"Section {len(pages) + 1}",
            "text": full,
            "segments": curr_segs,
            "ocr": False,
        })

    total_len = sum(len(p["text"]) for p in pages)
    return ParsedDocument(
        file_type="docx",
        page_count=len(pages),
        pages=pages,
        text_length=total_len,
    )


@register_parser(".txt")
def parse_txt(file_path: str) -> ParsedDocument:
    """Extract and normalize plain text files into logical units."""
    raw = normalize_text(_read_text_with_fallback(file_path))
    if not raw:
        return ParsedDocument(file_type="txt", page_count=0, pages=[], text_length=0)

    paragraphs = [p.strip() for p in raw.split("\n\n") if p.strip()]
    pages: list[dict] = []
    buf: list[str] = []
    buf_len = 0

    for para in paragraphs:
        if buf and buf_len + len(para) > 3000:
            text = "\n\n".join(buf)
            pages.append({
                "page": len(pages) + 1,
                "unit_label": f"Part {len(pages) + 1}",
                "text": text,
                "segments": [{"type": "text", "content": text, "section": "General"}],
                "ocr": False,
            })
            buf = []
            buf_len = 0
        buf.append(para)
        buf_len += len(para)

    if buf:
        text = "\n\n".join(buf)
        pages.append({
            "page": len(pages) + 1,
            "unit_label": f"Part {len(pages) + 1}",
            "text": text,
            "segments": [{"type": "text", "content": text, "section": "General"}],
            "ocr": False,
        })

    return ParsedDocument(
        file_type="txt",
        page_count=len(pages),
        pages=pages,
        text_length=sum(len(p["text"]) for p in pages),
    )


@register_parser(".md", ".markdown")
def parse_markdown(file_path: str) -> ParsedDocument:
    """Heading and section-aware extraction for Markdown files."""
    raw = normalize_text(_read_text_with_fallback(file_path))
    if not raw:
        return ParsedDocument(file_type="md", page_count=0, pages=[], text_length=0)

    heading_re = re.compile(r"^(#{1,6})\s+(.+)$")
    sections: list[tuple[str, list[str]]] = []
    current_title = "General"
    current_lines: list[str] = []

    for line in raw.split("\n"):
        m = heading_re.match(line.strip())
        if m:
            if current_lines:
                sections.append((current_title, current_lines))
            current_title = m.group(2).strip()[:90]
            current_lines = [line]
        else:
            current_lines.append(line)

    if current_lines:
        sections.append((current_title, current_lines))

    pages: list[dict] = []
    for title, lines in sections:
        body = normalize_text("\n".join(lines))
        if not body:
            continue
        # Detect markdown tables within section
        segments: list[dict] = []
        prose_buf: list[str] = []
        table_buf: list[str] = []

        def flush_prose() -> None:
            if prose_buf:
                txt = normalize_text("\n".join(prose_buf))
                if txt:
                    segments.append({"type": "text", "content": txt, "section": title})
                prose_buf.clear()

        def flush_table() -> None:
            if table_buf:
                tbl_txt = "\n".join(table_buf)
                segments.append({"type": "table", "content": tbl_txt, "section": title})
                table_buf.clear()

        for ln in body.split("\n"):
            if ln.strip().startswith("|") and "|" in ln.strip()[1:]:
                flush_prose()
                table_buf.append(ln.strip())
            else:
                flush_table()
                prose_buf.append(ln)
        flush_table()
        flush_prose()

        pages.append({
            "page": len(pages) + 1,
            "unit_label": title,
            "text": body,
            "segments": segments or [{"type": "text", "content": body, "section": title}],
            "ocr": False,
        })

    return ParsedDocument(
        file_type="md",
        page_count=len(pages),
        pages=pages,
        text_length=sum(len(p["text"]) for p in pages),
    )


@register_parser(".csv")
def parse_csv(file_path: str) -> ParsedDocument:
    """Row and column-aware extraction for CSV files, preserving header-value relationships."""
    raw = _read_text_with_fallback(file_path)
    if not raw.strip():
        return ParsedDocument(file_type="csv", page_count=0, pages=[], text_length=0)

    reader = csv.reader(raw.splitlines())
    rows = [[normalize_text(cell) for cell in r] for r in reader if any(c.strip() for c in r)]
    if not rows:
        return ParsedDocument(file_type="csv", page_count=0, pages=[], text_length=0)

    headers = rows[0]
    data_rows = rows[1:] if len(rows) > 1 else []
    batch_size = 25
    pages: list[dict] = []

    if not data_rows:
        md, kv = format_table_markdown_and_kv([headers])
        pages.append({
            "page": 1,
            "unit_label": "Rows 1-1",
            "text": md,
            "segments": [{"type": "table", "content": md, "table_kv_text": kv, "section": "CSV Table"}],
            "ocr": False,
        })
    else:
        for start in range(0, len(data_rows), batch_size):
            batch = data_rows[start : start + batch_size]
            md, kv = format_table_markdown_and_kv([headers] + batch)
            combined = f"{md}\n\n{kv}".strip() if kv else md
            end_row = start + len(batch)
            pages.append({
                "page": len(pages) + 1,
                "unit_label": f"Rows {start + 1}-{end_row}",
                "text": combined,
                "segments": [{
                    "type": "table",
                    "content": md,
                    "table_kv_text": kv,
                    "section": f"CSV Rows {start + 1}-{end_row}",
                }],
                "ocr": False,
            })

    return ParsedDocument(
        file_type="csv",
        page_count=len(pages),
        pages=pages,
        text_length=sum(len(p["text"]) for p in pages),
    )


@register_parser(".xlsx")
def parse_xlsx(file_path: str) -> ParsedDocument:
    """Sheet, table, row, and column extraction for Excel (.xlsx) workbooks."""
    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    pages: list[dict] = []

    try:
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows: list[list[str]] = []
            for row in ws.iter_rows(values_only=True):
                vals = [normalize_text(str(c)) if c is not None else "" for c in row]
                if any(vals):
                    rows.append(vals)
            if not rows:
                continue

            headers = rows[0]
            data_rows = rows[1:] if len(rows) > 1 else []
            batch_size = 30

            if not data_rows:
                md, kv = format_table_markdown_and_kv([headers])
                pages.append({
                    "page": len(pages) + 1,
                    "unit_label": f"Sheet: {sheet_name}",
                    "text": f"Sheet: {sheet_name}\n\n{md}",
                    "segments": [{
                        "type": "table",
                        "content": md,
                        "table_kv_text": kv,
                        "section": f"Sheet: {sheet_name}",
                    }],
                    "ocr": False,
                })
            else:
                for start in range(0, len(data_rows), batch_size):
                    batch = data_rows[start : start + batch_size]
                    md, kv = format_table_markdown_and_kv([headers] + batch)
                    label = (
                        f"Sheet: {sheet_name}"
                        if len(data_rows) <= batch_size
                        else f"Sheet: {sheet_name} (Rows {start + 1}-{start + len(batch)})"
                    )
                    text = f"{label}\n\n{md}\n\n{kv}".strip() if kv else f"{label}\n\n{md}"
                    pages.append({
                        "page": len(pages) + 1,
                        "unit_label": label,
                        "text": text,
                        "segments": [{
                            "type": "table",
                            "content": md,
                            "table_kv_text": kv,
                            "section": label,
                        }],
                        "ocr": False,
                    })
    finally:
        wb.close()

    return ParsedDocument(
        file_type="xlsx",
        page_count=len(pages),
        pages=pages,
        text_length=sum(len(p["text"]) for p in pages),
    )


@register_parser(".pptx")
def parse_pptx(file_path: str) -> ParsedDocument:
    """Slide-by-slide text and table extraction for PowerPoint (.pptx) presentations."""
    prs = Presentation(file_path)
    pages: list[dict] = []

    for idx, slide in enumerate(prs.slides, start=1):
        title = ""
        if slide.shapes.title and slide.shapes.title.text:
            title = normalize_text(slide.shapes.title.text)[:90]
        section = title or f"Slide {idx}"

        segments: list[dict] = []
        text_parts: list[str] = []

        for shape in slide.shapes:
            if shape.has_text_frame:
                txt = normalize_text(shape.text_frame.text)
                if txt:
                    text_parts.append(txt)
            if shape.has_table:
                if text_parts:
                    segments.append({
                        "type": "text",
                        "content": "\n".join(text_parts),
                        "section": section,
                    })
                    text_parts.clear()
                rows = [
                    [normalize_text(cell.text) for cell in row.cells]
                    for row in shape.table.rows
                ]
                md, kv = format_table_markdown_and_kv(rows)
                if md:
                    segments.append({
                        "type": "table",
                        "content": md,
                        "table_kv_text": kv,
                        "section": section,
                    })

        if text_parts:
            segments.append({
                "type": "text",
                "content": "\n".join(text_parts),
                "section": section,
            })

        full_text = "\n\n".join(seg["content"] for seg in segments).strip()
        if full_text:
            pages.append({
                "page": idx,
                "unit_label": f"Slide {idx}: {section}" if title else f"Slide {idx}",
                "text": full_text,
                "segments": segments,
                "ocr": False,
            })

    return ParsedDocument(
        file_type="pptx",
        page_count=len(pages),
        pages=pages,
        text_length=sum(len(p["text"]) for p in pages),
    )
