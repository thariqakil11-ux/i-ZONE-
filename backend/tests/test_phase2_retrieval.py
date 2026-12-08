"""Phase 2 unit and integration tests for parent-child chunking, BM25, and RetrievalEngine."""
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

from bm25_store import BM25Index, tokenize  # noqa: E402
from chunking import build_parent_child_chunks  # noqa: E402
from db import db_session, init_database  # noqa: E402
from retrieval_engine import (  # noqa: E402
    ContextBuilder,
    DocumentScopeResolver,
    EvidenceSelector,
    PassageReranker,
    QueryProcessor,
    RetrievalConfig,
    RetrievalEngine,
)


def _deterministic_embed(text: str, dim: int = 32) -> list[float]:
    """Lightweight bag-of-words deterministic embedding for offline unit tests."""
    vec = np.zeros(dim, dtype="float32")
    for tok in tokenize(text):
        h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
        vec[h % dim] += 1.0
    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return vec.tolist()


class TestPhase2Chunking(unittest.TestCase):
    def test_parent_child_prose_and_table_preservation(self) -> None:
        long_prose = " ".join(f"Sentence {i} describes thermal efficiency and battery storage." for i in range(45))
        table_md = (
            "| Model | RAM | Price |\n"
            "| --- | --- | --- |\n"
            "| Alpha-1 | 8 GB | $499 |\n"
            "| Beta-2 | 16 GB | $799 |\n"
            "| Gamma-3 | 32 GB | $1299 |\n"
            "| Delta-4 | 64 GB | $1999 |"
        )
        pages = [
            {
                "page": 1,
                "unit_label": "Page 1",
                "text": long_prose,
                "segments": [
                    {"type": "text", "content": long_prose, "section": "Hardware Specs"},
                    {"type": "table", "content": table_md, "section": "Pricing Table"},
                ],
            }
        ]
        parents, children = build_parent_child_chunks(
            "doc_test1", pages, parent_size=1500, child_size=320, child_overlap=60
        )
        self.assertGreaterEqual(len(parents), 2)
        self.assertGreater(len(children), len(parents))
        for c in children:
            self.assertIn("parent_id", c)
            self.assertIn("chunk_id", c)
            self.assertIn("parent_text", c)
            self.assertEqual(c["document_id"], "doc_test1")

        table_children = [c for c in children if c["has_table"]]
        self.assertGreaterEqual(len(table_children), 1)
        # Every split table child must retain header-value relationships
        for tc in table_children:
            self.assertIn("Model:", tc["text"])
            self.assertIn("RAM:", tc["text"])


class TestPhase2BM25AndQuery(unittest.TestCase):
    def test_bm25_save_load_and_score(self) -> None:
        chunks = [
            {"section": "Warranty", "text": "The product warranty period is 24 months from purchase."},
            {"section": "Shipping", "text": "Standard shipping takes 5 business days."},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "doc_x.json")
            idx = BM25Index.from_chunks(chunks)
            idx.save(path)
            loaded = BM25Index.load(path)
            scores = loaded.score(tokenize("warranty period"))
            self.assertGreater(scores[0], scores[1])

    def test_query_processor_followup_and_compound(self) -> None:
        qp = QueryProcessor()
        p1 = qp.process("What about the exclusions?", history=["What is the warranty period?"])
        self.assertIn("warranty", p1.contextualized_query.lower())
        self.assertEqual(len(p1.sub_queries), 1)

        p2 = qp.process("What is the warranty period? And what are the exclusions?")
        self.assertEqual(len(p2.sub_queries), 2)

        exp_q, extra = qp.expand_conservative("warranty exclusions")
        self.assertTrue(len(extra) > 0)
        self.assertIn("guarantee", exp_q)


class TestPhase2RetrievalEngine(unittest.TestCase):
    def _build_temp_doc(
        self,
        tmp_dir: str,
        db_path: str,
        doc_id: str,
        filename: str,
        pages: list[dict],
        legacy_flat: bool = False,
    ) -> None:
        idx_dir = os.path.join(tmp_dir, "indexes")
        chk_dir = os.path.join(tmp_dir, "chunks")
        bm_dir = os.path.join(tmp_dir, "bm25")
        os.makedirs(idx_dir, exist_ok=True)
        os.makedirs(chk_dir, exist_ok=True)
        os.makedirs(bm_dir, exist_ok=True)

        if legacy_flat:
            chunks = [
                {"chunk_index": 1, "page": 1, "section": "Overview", "has_table": False, "text": pages[0]["text"]}
            ]
        else:
            _, chunks = build_parent_child_chunks(doc_id, pages, parent_size=1500, child_size=450, child_overlap=80)

        vecs = np.array([_deterministic_embed(c["text"]) for c in chunks], dtype="float32")
        index = faiss.IndexFlatL2(vecs.shape[1])
        index.add(vecs)
        faiss.write_index(index, os.path.join(idx_dir, f"{doc_id}.faiss"))
        with open(os.path.join(chk_dir, f"{doc_id}.json"), "w", encoding="utf-8") as f:
            json.dump(chunks, f)

        with db_session(db_path) as con:
            con.execute(
                "INSERT INTO documents (document_id, filename, created_at, total_chunks, status) VALUES (?,?,?,?,?)",
                (doc_id, filename, "2026-12-08T10:00:00", len(chunks), "Ready"),
            )

    def test_single_multi_collection_and_legacy_retrieval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "test.db")
            init_database(db_path)

            self._build_temp_doc(
                tmp,
                db_path,
                "doc_manual",
                "device_manual.pdf",
                [
                    {
                        "page": 1,
                        "unit_label": "Page 1",
                        "text": "Warranty",
                        "segments": [
                            {
                                "type": "text",
                                "section": "Warranty Coverage",
                                "content": (
                                    "The hardware warranty period is 24 months from the date of delivery. "
                                    "Exclusions include damage caused by misuse, liquid spills, and unauthorized modifications."
                                ),
                            }
                        ],
                    }
                ],
            )
            self._build_temp_doc(
                tmp,
                db_path,
                "doc_finance",
                "q4_report.xlsx",
                [
                    {
                        "page": 1,
                        "unit_label": "Sheet: Summary",
                        "text": "Revenue",
                        "segments": [
                            {
                                "type": "table",
                                "section": "Sheet: Summary",
                                "content": "| Quarter | Revenue | Margin |\n| --- | --- | --- |\n| Q4 2025 | $4.2 million | 28% |",
                            }
                        ],
                    }
                ],
            )
            self._build_temp_doc(
                tmp,
                db_path,
                "doc_legacy",
                "legacy_note.pdf",
                [{"page": 1, "text": "Legacy solar inverter efficiency is 97.5% under standard test conditions."}],
                legacy_flat=True,
            )

            # Create collection with doc_manual and doc_finance (NOT doc_legacy)
            with db_session(db_path) as con:
                con.execute(
                    "INSERT INTO collections (collection_id, name, description, workspace, created_at) VALUES (?,?,?,?,?)",
                    ("col_1", "Product & Finance", "", "Default", "2026-12-08T10:00:00"),
                )
                con.execute(
                    "INSERT INTO collection_documents VALUES ('col_1', 'doc_manual', '2026-12-08T10:00:00')"
                )
                con.execute(
                    "INSERT INTO collection_documents VALUES ('col_1', 'doc_finance', '2026-12-08T10:00:00')"
                )

            with patch("utils.INDEX_DIR", os.path.join(tmp, "indexes")), \
                 patch("utils.CHUNKS_DIR", os.path.join(tmp, "chunks")), \
                 patch("utils._doc_index_cache", {}), \
                 patch("bm25_store.config") as mock_bm_cfg, \
                 patch("retrieval_engine.get_embedding", side_effect=_deterministic_embed):
                mock_bm_cfg.bm25_dir = os.path.join(tmp, "bm25")

                engine = RetrievalEngine()

                # 1. Single-doc follow-up retrieval
                res1 = engine.search(
                    db_path,
                    query="What about the exclusions?",
                    scope_type="single",
                    document_ids=["doc_manual"],
                    history=["What is the warranty period?"],
                )
                self.assertTrue(res1.sufficient)
                self.assertEqual(res1.document_ids, ["doc_manual"])
                self.assertIn("unauthorized modifications", res1.context_text)
                self.assertEqual(res1.citations[0]["filename"], "device_manual.pdf")

                # 2. Collection scope isolation: must NOT retrieve from doc_legacy
                res_col = engine.search(
                    db_path,
                    query="What was Q4 2025 revenue?",
                    scope_type="collection",
                    collection_id="col_1",
                )
                self.assertTrue(res_col.sufficient)
                self.assertEqual(res_col.citations[0]["document_id"], "doc_finance")
                self.assertNotIn("doc_legacy", [c["document_id"] for c in res_col.citations])

                # 3. Legacy flat chunk compatibility
                res_leg = engine.search(
                    db_path,
                    query="solar inverter efficiency",
                    scope_type="single",
                    document_ids=["doc_legacy"],
                )
                self.assertTrue(res_leg.sufficient)
                self.assertIn("97.5%", res_leg.context_text)

                # 4. Out-of-domain / unanswerable query -> insufficient
                res_none = engine.search(
                    db_path,
                    query="What is the recipe for chocolate soufflé?",
                    scope_type="single",
                    document_ids=["doc_manual"],
                )
                self.assertFalse(res_none.sufficient)

                # 5. Summary intent query -> must retrieve representative chunks and be sufficient
                res_sum = engine.search(
                    db_path,
                    query="summarize the whole contents of the document",
                    scope_type="single",
                    document_ids=["doc_legacy"],
                )
                self.assertTrue(res_sum.sufficient)
                self.assertIn("97.5%", res_sum.context_text)


if __name__ == "__main__":
    unittest.main()
