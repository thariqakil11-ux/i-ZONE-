import io
import json
import re
from datetime import datetime
import fitz
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from docx import Document
from docx.shared import Pt, RGBColor
from utils import ask_ollama

REPORT_TITLES = {
    "executive": "Executive Summary Report",
    "risk": "Risk Assessment Report",
    "compliance": "Compliance & Obligations Report",
}


def generate_report_text(
    report_type: str,
    filename: str,
    chunks: list[dict],
    final_report: str,
    structured: dict,
) -> str:
    """Generate tailored business deliverable text for executive, risk, or compliance reports."""
    rtype = report_type if report_type in REPORT_TITLES else "executive"

    if rtype == "executive" and final_report.strip():
        return final_report.strip()

    excerpts = "\n\n".join(
        f"[Page {c.get('page', 1)}] {c.get('text', '')}" for c in chunks[:4]
    )[:2400]
    structured_brief = json.dumps(structured, ensure_ascii=False)[:900]

    if rtype == "risk":
        prompt = f"""
Generate a concise, decision-ready Risk Assessment Report for "{filename}".
Include:
1. High / Medium / Low Risks with business impact
2. Financial & Penalty Exposure
3. Recommended Mitigations

Structured Data: {structured_brief}
Document Excerpts:
{excerpts}
"""
    elif rtype == "compliance":
        prompt = f"""
Generate a concise Compliance & Obligations Report for "{filename}".
Include:
1. Mandatory Standards, Security & Data Residency Requirements
2. Key Contractual Obligations & SLAs
3. Potential Compliance Gaps or Audit Red Flags

Structured Data: {structured_brief}
Document Excerpts:
{excerpts}
"""
    else:
        prompt = f"""
Generate a concise Executive Summary Report for "{filename}".
Include:
1. Scope & Purpose
2. Key Dates, Deadlines & Financials
3. Major Risks & Final Recommendation

Structured Data: {structured_brief}
Document Excerpts:
{excerpts}
"""

    result = ask_ollama(prompt, num_predict=360)
    return result.strip() if result and result != "Error" else (final_report or "No report content available.")


def _clean_md(text: str) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"\1", text).replace("`", "")


def build_pdf_report(report_type: str, filename: str, body_text: str) -> bytes:
    """Render a clean multi-page PDF deliverable using PyMuPDF."""
    title = REPORT_TITLES.get(report_type, "Executive Summary Report")
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)

    # Classic Blue Header Banner
    page.draw_rect(fitz.Rect(0, 0, 595, 78), color=(0.043, 0.106, 0.212), fill=(0.043, 0.106, 0.212))
    page.insert_text((40, 32), f"iZone | {title}", fontsize=16, color=(0.96, 0.82, 0.38))
    page.insert_text(
        (40, 54),
        f"Source: {filename}   |   Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        fontsize=9.5,
        color=(0.18, 0.83, 0.75),
    )

    clean_body = _clean_md(body_text)
    y = 102
    margin_x = 40
    max_width = 515
    line_height = 15

    for para in clean_body.splitlines():
        line = para.strip()
        if not line:
            y += 8
            continue

        words = line.split()
        current = ""
        wrapped_lines = []
        for w in words:
            candidate = f"{current} {w}".strip()
            if len(candidate) * 5.2 > max_width and current:
                wrapped_lines.append(current)
                current = w
            else:
                current = candidate
        if current:
            wrapped_lines.append(current)

        for wl in wrapped_lines:
            if y > 790:
                page = doc.new_page(width=595, height=842)
                y = 50
            page.insert_text((margin_x, y), wl, fontsize=10.5, color=(0.1, 0.14, 0.22))
            y += line_height

    buf = doc.tobytes()
    doc.close()
    return buf


def build_docx_report(report_type: str, filename: str, body_text: str, structured: dict) -> bytes:
    """Render a formatted Word (.docx) deliverable with python-docx."""
    title = REPORT_TITLES.get(report_type, "Executive Summary Report")
    doc = Document()

    h = doc.add_heading(f"iZone — {title}", level=0)
    if h.runs:
        h.runs[0].font.color.rgb = RGBColor(11, 27, 54)

    meta = doc.add_paragraph(f"Source Document: {filename}  |  Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    if meta.runs:
        meta.runs[0].font.size = Pt(9.5)
        meta.runs[0].font.color.rgb = RGBColor(100, 116, 139)

    for raw in body_text.splitlines():
        line = raw.strip()
        if not line:
            continue
        clean = _clean_md(line)
        if line.startswith("#"):
            doc.add_heading(clean.lstrip("# ").strip(), level=2)
        elif line.startswith(("- ", "* ")):
            doc.add_paragraph(clean[2:].strip(), style="List Bullet")
        else:
            doc.add_paragraph(clean)

    # Append structured tables if available
    dates = structured.get("dates") or []
    if dates:
        doc.add_heading("Extracted Dates & Deadlines", level=2)
        tbl = doc.add_table(rows=1, cols=3)
        tbl.style = "Table Grid"
        hdr = tbl.rows[0].cells
        hdr[0].text, hdr[1].text, hdr[2].text = "Date", "Description", "Page"
        for d in dates:
            row = tbl.add_row().cells
            row[0].text = str(d.get("date", ""))
            row[1].text = str(d.get("label", ""))
            row[2].text = str(d.get("page", ""))

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_deadlines_xlsx(filename: str, structured: dict) -> bytes:
    """Generate an Excel (.xlsx) workbook with Dates/Deadlines and Action Items."""
    wb = openpyxl.Workbook()
    header_fill = PatternFill(start_color="0B1B36", end_color="0B1B36", fill_type="solid")
    header_font = Font(color="F5D061", bold=True, size=11)

    ws1 = wb.active
    ws1.title = "Deadlines & Dates"
    headers1 = ["Source Document", "Date / Deadline", "Description", "Page"]
    ws1.append(headers1)
    for col_idx in range(1, len(headers1) + 1):
        cell = ws1.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="left")

    dates = structured.get("dates") or []
    if not dates:
        ws1.append([filename, "None detected", "No explicit dates extracted", "-"])
    else:
        for d in dates:
            ws1.append([
                str(d.get("source_document") or filename),
                str(d.get("date", "")),
                str(d.get("label", "Date / Deadline")),
                str(d.get("page", "")),
            ])

    ws2 = wb.create_sheet("Action Items")
    headers2 = ["Source Document", "Task", "Owner", "Due Date", "Page"]
    ws2.append(headers2)
    for col_idx in range(1, len(headers2) + 1):
        cell = ws2.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font

    actions = structured.get("action_items") or []
    if not actions:
        ws2.append([filename, "No explicit action items detected", "-", "-", "-"])
    else:
        for a in actions:
            ws2.append([
                str(a.get("source_document") or filename),
                str(a.get("task", "")),
                str(a.get("owner", "")),
                str(a.get("due_date", "")),
                str(a.get("page", "")),
            ])

    for ws in (ws1, ws2):
        for col in ws.columns:
            max_len = max((len(str(c.value or "")) for c in col), default=12)
            ws.column_dimensions[col[0].column_letter].width = min(48, max(14, max_len + 4))

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
