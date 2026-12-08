"""Phase 1 unit and integration tests for domain-independent ingestion."""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

import fitz
import openpyxl
from docx import Document as DocxDocument
from pptx import Presentation

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from db import init_database  # noqa: E402
from ingestion.models import IngestionStatus  # noqa: E402
from ingestion.parsers import get_supported_extensions, parse_document  # noqa: E402
from ingestion.service import (  # noqa: E402
    create_pending_document,
    delete_document_complete,
    get_document_status,
    run_ingestion_sync,
    validate_upload_bytes,
)


def _make_pdf(path: str) -> None:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 60), "SECTION 1: INTRODUCTION\nThis is a general technical report on solar microgrids.")
    doc.save(path)
    doc.close()


def _make_docx(path: str) -> None:
    doc = DocxDocument()
    doc.add_heading("Project Architecture", level=1)
    doc.add_paragraph("The system uses an event-driven ingestion pipeline.")
    tbl = doc.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "Component"
    tbl.cell(0, 1).text = "Owner"
    tbl.cell(1, 0).text = "Parser"
    tbl.cell(1, 1).text = "Core Team"
    doc.save(path)


def _make_xlsx(path: str) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Metrics"
    ws.append(["Metric", "Q1", "Q2"])
    ws.append(["Latency_ms", "120", "95"])
    ws.append(["Throughput_rps", "450", "610"])
    wb.save(path)
    wb.close()


def _make_pptx(path: str) -> None:
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Quarterly Review"
    slide.placeholders[1].text = "Revenue grew 18% year-over-year across all regions."
    tbl_shape = slide.shapes.add_table(2, 2, 100000, 2000000, 4000000, 1000000)
    tbl = tbl_shape.table
    tbl.cell(0, 0).text = "Region"
    tbl.cell(0, 1).text = "Growth"
    tbl.cell(1, 0).text = "EMEA"
    tbl.cell(1, 1).text = "22%"
    prs.save(path)


class TestPhase1Parsers(unittest.TestCase):
    def test_supported_extensions_registered(self) -> None:
        exts = set(get_supported_extensions())
        for expected in (".pdf", ".docx", ".txt", ".md", ".csv", ".xlsx", ".pptx"):
            self.assertIn(expected, exts)

    def test_unsupported_format_raises_clear_error(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            parse_document("malware.exe")
        self.assertIn("Unsupported file format", str(ctx.exception))

    def test_all_seven_formats_parse(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdf_p = os.path.join(tmp, "sample.pdf")
            docx_p = os.path.join(tmp, "sample.docx")
            txt_p = os.path.join(tmp, "sample.txt")
            md_p = os.path.join(tmp, "sample.md")
            csv_p = os.path.join(tmp, "sample.csv")
            xlsx_p = os.path.join(tmp, "sample.xlsx")
            pptx_p = os.path.join(tmp, "sample.pptx")

            _make_pdf(pdf_p)
            _make_docx(docx_p)
            with open(txt_p, "w", encoding="utf-8") as f:
                f.write("Plain text research note.\n\nSecond paragraph with details.")
            with open(md_p, "w", encoding="utf-8") as f:
                f.write("# Overview\n\nMarkdown body.\n\n| Item | Value |\n| --- | --- |\n| CPU | i5 |\n")
            with open(csv_p, "w", encoding="utf-8") as f:
                f.write("Name,Role,Score\nAlice,Engineer,98\nBob,Analyst,91\n")
            _make_xlsx(xlsx_p)
            _make_pptx(pptx_p)

            res_pdf = parse_document(pdf_p)
            self.assertEqual(res_pdf.file_type, "pdf")
            self.assertGreaterEqual(res_pdf.page_count, 1)
            self.assertIn("solar microgrids", res_pdf.pages[0]["text"])

            res_docx = parse_document(docx_p)
            self.assertEqual(res_docx.file_type, "docx")
            self.assertIn("Project Architecture", res_docx.pages[0]["text"])
            self.assertIn("Core Team", res_docx.pages[0]["text"])

            res_txt = parse_document(txt_p)
            self.assertEqual(res_txt.file_type, "txt")
            self.assertIn("Plain text research note", res_txt.pages[0]["text"])

            res_md = parse_document(md_p)
            self.assertEqual(res_md.file_type, "md")
            self.assertEqual(res_md.pages[0]["unit_label"], "Overview")
            self.assertTrue(any(s["type"] == "table" for s in res_md.pages[0]["segments"]))

            res_csv = parse_document(csv_p)
            self.assertEqual(res_csv.file_type, "csv")
            self.assertIn("Name: Alice", res_csv.pages[0]["text"])

            res_xlsx = parse_document(xlsx_p)
            self.assertEqual(res_xlsx.file_type, "xlsx")
            self.assertIn("Sheet: Metrics", res_xlsx.pages[0]["unit_label"])
            self.assertIn("Metric: Latency_ms | Q1: 120", res_xlsx.pages[0]["text"])

            res_pptx = parse_document(pptx_p)
            self.assertEqual(res_pptx.file_type, "pptx")
            self.assertIn("Quarterly Review", res_pptx.pages[0]["text"])
            self.assertIn("EMEA", res_pptx.pages[0]["text"])


class TestPhase1LifecycleAndDB(unittest.TestCase):
    def test_legacy_db_migration_preserves_existing_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "legacy.db")
            con = sqlite3.connect(db_path)
            con.execute(
                """
                CREATE TABLE documents (
                    document_id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    total_chunks INTEGER NOT NULL
                )
                """
            )
            con.execute(
                "INSERT INTO documents VALUES ('doc_legacy1', 'old.pdf', '2026-01-01T00:00:00', 4)"
            )
            con.commit()
            con.close()

            init_database(db_path)

            con = sqlite3.connect(db_path)
            row = con.execute(
                "SELECT document_id, filename, status, file_type FROM documents WHERE document_id='doc_legacy1'"
            ).fetchone()
            con.close()
            self.assertEqual(row, ("doc_legacy1", "old.pdf", "Ready", "pdf"))

    def test_validation_rejects_empty_and_unsupported(self) -> None:
        v_bad = validate_upload_bytes("image.png", b"123")
        self.assertFalse(v_bad.valid)
        self.assertIn("Unsupported file format", v_bad.error)

        v_empty = validate_upload_bytes("notes.txt", b"")
        self.assertFalse(v_empty.valid)
        self.assertIn("empty", v_empty.error.lower())

    def test_ingestion_lifecycle_and_failure_safety(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "test.db")
            init_database(db_path)
            content = b"# Title\n\nThis document has enough content to be chunked and indexed properly."
            val = validate_upload_bytes("notes.md", content, db_path)
            self.assertTrue(val.valid)

            with patch("ingestion.service.config") as mock_cfg:
                mock_cfg.upload_dir = tmp
                mock_cfg.embedding_model = "nomic-embed-text"
                mock_cfg.parent_chunk_size = 1500
                mock_cfg.child_chunk_size = 480
                mock_cfg.child_chunk_overlap = 80
                mock_cfg.max_file_size_bytes = 50 * 1024 * 1024
                doc_id, job_id, path = create_pending_document(db_path, "notes.md", content, val)

                # Simulate index failure -> must mark Failed, never Ready
                with patch("ingestion.service.create_document_index", side_effect=RuntimeError("Ollama down")):
                    res = run_ingestion_sync(doc_id, job_id, path, db_path)
                self.assertEqual(res["status"], IngestionStatus.FAILED.value)
                st = get_document_status(doc_id, db_path)
                self.assertEqual(st["status"], IngestionStatus.FAILED.value)
                self.assertIn("Ollama down", st["error_message"])

                # Now succeed -> must mark Ready + detect duplicate on next upload
                with patch("ingestion.service.create_document_index", return_value=(1, 768)):
                    res_ok = run_ingestion_sync(doc_id, job_id, path, db_path)
                self.assertEqual(res_ok["status"], IngestionStatus.READY.value)
                st_ok = get_document_status(doc_id, db_path)
                self.assertEqual(st_ok["status"], IngestionStatus.READY.value)
                self.assertEqual(st_ok["total_chunks"], 1)

                val_dup = validate_upload_bytes("notes_copy.md", content, db_path)
                self.assertTrue(val_dup.is_duplicate)
                self.assertEqual(val_dup.duplicate_of, doc_id)

                # Cleanup
                with patch("ingestion.service.delete_document_files"):
                    deleted = delete_document_complete(doc_id, db_path)
                self.assertTrue(deleted)
                self.assertIsNone(get_document_status(doc_id, db_path))


class TestPhase1API(unittest.TestCase):
    def test_upload_status_and_validation_endpoints(self) -> None:
        from fastapi.testclient import TestClient
        import main

        with tempfile.TemporaryDirectory() as tmp:
            test_db = os.path.join(tmp, "api_test.db")
            init_database(test_db)
            from operations import init_operations_tables
            init_operations_tables(test_db)

            old_db = main.DB_PATH
            main.DB_PATH = test_db
            try:
                client = TestClient(main.app)

                # Unsupported format -> 400
                r_bad = client.post(
                    "/documents/upload",
                    files=[("files", ("bad.bin", b"1234", "application/octet-stream"))],
                )
                self.assertEqual(r_bad.status_code, 400)
                self.assertIn("Unsupported file format", r_bad.json()["error"])

                # Valid multi-file upload -> 202
                with patch("main.ingestion_worker.enqueue") as mock_enq:
                    r_ok = client.post(
                        "/documents/upload",
                        files=[
                            ("files", ("readme.md", b"# Hello\n\nWorld content here.", "text/markdown")),
                            ("files", ("bad.exe", b"mz", "application/octet-stream")),
                        ],
                        data={"tags": "engineering, architecture", "category": "Docs"},
                    )
                    self.assertEqual(r_ok.status_code, 202)
                    body = r_ok.json()
                    self.assertEqual(len(body["accepted"]), 1)
                    self.assertEqual(len(body["rejected"]), 1)
                    doc_id = body["accepted"][0]["document_id"]
                    self.assertEqual(mock_enq.call_count, 1)

                    r_st = client.get(f"/documents/{doc_id}/status")
                    self.assertEqual(r_st.status_code, 200)
                    self.assertEqual(r_st.json()["status"], "Uploaded")

                    r_list = client.get("/documents")
                    self.assertEqual(r_list.status_code, 200)
                    self.assertTrue(any(d["document_id"] == doc_id for d in r_list.json()["documents"]))

                    r_del = client.delete(f"/documents/{doc_id}")
                    self.assertEqual(r_del.status_code, 200)
            finally:
                main.DB_PATH = old_db


if __name__ == "__main__":
    unittest.main()
