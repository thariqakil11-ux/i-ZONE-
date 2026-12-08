"""Phase 3 & 4 unit and integration tests for persistent conversations, grounding, and chat."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

import faiss
import numpy as np

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from bm25_store import tokenize  # noqa: E402
from chunking import build_parent_child_chunks  # noqa: E402
from db import db_session, init_database  # noqa: E402
from grounding import validate_grounding  # noqa: E402


def _deterministic_embed(text: str, dim: int = 32) -> list[float]:
    vec = np.zeros(dim, dtype="float32")
    for tok in tokenize(text):
        h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
        vec[h % dim] += 1.0
    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return vec.tolist()


class TestPhase4Grounding(unittest.TestCase):
    def test_semantic_number_and_currency_equivalents_pass(self) -> None:
        evidence = "Notice period is 45 days. Total fee is $120,000 effective March 1, 2026 by Apex Cloud."
        answer = "The notice period is forty-five days and the fee is USD 120,000 starting March 1, 2026 with Apex Cloud."
        report = validate_grounding(answer, evidence)
        self.assertTrue(report.grounded, f"Unexpected unsupported claims: {report.all_unsupported}")

    def test_unsupported_claims_are_flagged(self) -> None:
        evidence = "The warranty period is 24 months."
        answer = "The warranty period is 36 months and costs $50,000."
        report = validate_grounding(answer, evidence)
        self.assertFalse(report.grounded)
        self.assertIn("36", report.unsupported_numbers)
        self.assertTrue(len(report.unsupported_currencies) > 0)


class TestPhase3And4ChatAPI(unittest.TestCase):
    def _seed_doc(self, tmp: str, db_path: str, doc_id: str, filename: str, pages: list[dict]) -> None:
        idx_dir = os.path.join(tmp, "indexes")
        chk_dir = os.path.join(tmp, "chunks")
        bm_dir = os.path.join(tmp, "bm25")
        os.makedirs(idx_dir, exist_ok=True)
        os.makedirs(chk_dir, exist_ok=True)
        os.makedirs(bm_dir, exist_ok=True)

        _, chunks = build_parent_child_chunks(doc_id, pages, parent_size=1500, child_size=450, child_overlap=80)
        vecs = np.array([_deterministic_embed(c["text"]) for c in chunks], dtype="float32")
        index = faiss.IndexFlatL2(vecs.shape[1])
        index.add(vecs)
        faiss.write_index(index, os.path.join(idx_dir, f"{doc_id}.faiss"))
        with open(os.path.join(chk_dir, f"{doc_id}.json"), "w", encoding="utf-8") as f:
            json.dump(chunks, f)

        with db_session(db_path) as con:
            con.execute(
                "INSERT INTO documents (document_id, filename, created_at, total_chunks, page_count, status) VALUES (?,?,?,?,?,?)",
                (doc_id, filename, "2026-12-08T10:00:00", len(chunks), len(pages), "Ready"),
            )

    def test_conversation_lifecycle_chat_followup_regenerate_and_refusal(self) -> None:
        from fastapi.testclient import TestClient
        import main

        with tempfile.TemporaryDirectory() as tmp:
            test_db = os.path.join(tmp, "chat_test.db")
            init_database(test_db)

            self._seed_doc(
                tmp,
                test_db,
                "doc_a",
                "product_guide.pdf",
                [
                    {
                        "page": 1,
                        "unit_label": "Page 1",
                        "text": "Warranty",
                        "segments": [
                            {
                                "type": "text",
                                "section": "Warranty",
                                "content": (
                                    "The warranty period is 24 months from purchase. "
                                    "Exclusions include misuse and unauthorized modifications."
                                ),
                            }
                        ],
                    }
                ],
            )
            self._seed_doc(
                tmp,
                test_db,
                "doc_b",
                "pricing.xlsx",
                [
                    {
                        "page": 1,
                        "unit_label": "Sheet: Pricing",
                        "text": "Pricing",
                        "segments": [
                            {
                                "type": "table",
                                "section": "Sheet: Pricing",
                                "content": "| Plan | Price |\n| --- | --- |\n| Pro | $120,000 |",
                            }
                        ],
                    }
                ],
            )

            old_db = main.DB_PATH
            main.DB_PATH = test_db
            try:
                client = TestClient(main.app)

                # Collection create, get, patch
                r_col = client.post("/collections", json={"name": "Docs", "description": "Initial"})
                self.assertEqual(r_col.status_code, 200)
                col_id = r_col.json()["collection_id"]
                r_col_patch = client.patch(f"/collections/{col_id}", json={"name": "Product Docs"})
                self.assertEqual(r_col_patch.status_code, 200)
                self.assertEqual(r_col_patch.json()["name"], "Product Docs")

                # Create conversation scoped to doc_a
                r_conv = client.post(
                    "/conversations",
                    json={"title": "New Conversation", "scope_type": "single", "scope_document_ids": ["doc_a"]},
                )
                self.assertEqual(r_conv.status_code, 200)
                conv_id = r_conv.json()["conversation_id"]

                def fake_ollama(prompt: str, **kwargs) -> str:
                    q_line = ""
                    for ln in prompt.splitlines():
                        if ln.startswith("User Question:"):
                            q_line = ln.lower()
                            break
                    if "exclusions" in q_line:
                        return "The document excludes misuse and unauthorized modifications."
                    if "warranty" in q_line:
                        return "The warranty period is 24 months from purchase."
                    if "plan" in q_line or "price" in q_line:
                        return "The Pro plan price is $120,000."
                    return "I couldn't find sufficient supporting information in the selected documents."

                with patch("utils.INDEX_DIR", os.path.join(tmp, "indexes")), \
                     patch("utils.CHUNKS_DIR", os.path.join(tmp, "chunks")), \
                     patch("utils._doc_index_cache", {}), \
                     patch("bm25_store.config") as mock_bm_cfg, \
                     patch("retrieval_engine.get_embedding", side_effect=_deterministic_embed), \
                     patch("chat_service.ask_ollama", side_effect=fake_ollama):
                    mock_bm_cfg.bm25_dir = os.path.join(tmp, "bm25")

                    # Turn 1: warranty question (auto-titles conversation)
                    r1 = client.post(
                        f"/conversations/{conv_id}/messages",
                        json={"content": "What is the warranty period?"},
                    )
                    self.assertEqual(r1.status_code, 200)
                    msg1 = r1.json()["assistant_message"]
                    self.assertIn("24 months", msg1["content"])
                    self.assertFalse(msg1["insufficient_evidence"])
                    self.assertGreaterEqual(len(msg1["citations"]), 1)

                    # Turn 2: follow-up question
                    r2 = client.post(
                        f"/conversations/{conv_id}/messages",
                        json={"content": "What about the exclusions?"},
                    )
                    self.assertEqual(r2.status_code, 200)
                    msg2 = r2.json()["assistant_message"]
                    self.assertIn("unauthorized modifications", msg2["content"])

                    # Turn 3: unanswerable question -> refusal
                    r3 = client.post(
                        f"/conversations/{conv_id}/messages",
                        json={"content": "What is the recipe for blueberry pancakes?"},
                    )
                    self.assertEqual(r3.status_code, 200)
                    msg3 = r3.json()["assistant_message"]
                    self.assertTrue(msg3["insufficient_evidence"])
                    self.assertEqual(msg3["citations"], [])

                    # Switch scope to multiple docs (doc_a + doc_b) without losing history
                    r_patch = client.patch(
                        f"/conversations/{conv_id}",
                        json={"scope_type": "multiple", "scope_document_ids": ["doc_a", "doc_b"]},
                    )
                    self.assertEqual(r_patch.status_code, 200)
                    self.assertEqual(r_patch.json()["scope_type"], "multiple")

                    r4 = client.post(
                        f"/conversations/{conv_id}/messages",
                        json={"content": "What is the Pro plan price?"},
                    )
                    self.assertEqual(r4.status_code, 200)
                    self.assertIn("$120,000", r4.json()["assistant_message"]["content"])

                    # Regenerate last answer
                    r_regen = client.post(f"/conversations/{conv_id}/regenerate", json={})
                    self.assertEqual(r_regen.status_code, 200)
                    self.assertIn("$120,000", r_regen.json()["assistant_message"]["content"])

                    # Preview endpoint for citation navigation
                    r_prev = client.get("/documents/doc_a/preview?page=1")
                    self.assertEqual(r_prev.status_code, 200)
                    self.assertEqual(r_prev.json()["pages"][0]["page"], 1)

                # Verify conversation persisted and auto-titled
                r_detail = client.get(f"/conversations/{conv_id}")
                self.assertEqual(r_detail.status_code, 200)
                self.assertEqual(r_detail.json()["title"], "What is the warranty period?")
                self.assertEqual(len(r_detail.json()["messages"]), 8)

                # Delete conversation
                r_del = client.delete(f"/conversations/{conv_id}")
                self.assertEqual(r_del.status_code, 200)
                self.assertEqual(client.get(f"/conversations/{conv_id}").status_code, 404)
            finally:
                main.DB_PATH = old_db


if __name__ == "__main__":
    unittest.main()
