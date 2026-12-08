"""Unified, domain-independent RAG Retrieval Engine for single and multi-document search."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from bm25_store import load_or_build_bm25_index, tokenize
from db import db_session
from utils import get_embedding, load_document_index

_DATE_RE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}"
    r"|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2},?\s+\d{4}"
    r"|\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{4})\b",
    re.IGNORECASE,
)
_CURRENCY_RE = re.compile(
    r"(?:[$€£¥₹]\s?\d[\d,]*(?:\.\d+)?|\b\d[\d,]*(?:\.\d+)?\s?(?:usd|eur|gbp|inr|million|billion)\b)",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(r"\b\d+(?:[.,]\d+)?%?\b")
_SUMMARY_INTENT_RE = re.compile(
    r"\b(summarize|summarise|summary|overview|tl;?dr|whole contents|entire document|full document|what is (?:this|the) (?:document|file|pdf|paper|report) about|key (?:points|takeaways|findings)|main topics)\b",
    re.IGNORECASE,
)

_GENERAL_EXPANSIONS: dict[str, list[str]] = {
    "cost": ["price", "fee", "amount", "budget", "expense"],
    "price": ["cost", "fee", "rate", "amount"],
    "deadline": ["due", "date", "schedule", "timeline"],
    "date": ["deadline", "schedule", "effective", "period"],
    "limit": ["cap", "maximum", "threshold", "ceiling"],
    "require": ["requirement", "mandatory", "must", "condition"],
    "requirement": ["require", "mandatory", "criteria", "specification"],
    "summary": ["overview", "abstract", "conclusion", "findings"],
    "error": ["issue", "failure", "bug", "defect"],
    "exclude": ["exclusion", "exception", "not covered", "exempt"],
    "exclusions": ["exclude", "exception", "limitation", "not covered"],
    "warranty": ["guarantee", "coverage", "support", "defect"],
    "revenue": ["income", "sales", "earnings", "turnover"],
    "method": ["approach", "methodology", "architecture", "algorithm"],
}


@dataclass
class RetrievalConfig:
    """Configurable retrieval, reranking, and context construction parameters."""

    top_k: int = 6
    per_doc_candidates: int = 12
    rrf_k: int = 60
    min_rerank_score: float = 0.28
    adaptive_ratio: float = 0.52
    max_context_chars: int = 4200
    hydrate_parents: bool = True
    enable_query_expansion: bool = True
    weak_score_threshold: float = 0.42
    max_subqueries: int = 3
    dedupe_jaccard_threshold: float = 0.78


@dataclass
class ProcessedQuery:
    original_query: str
    contextualized_query: str
    sub_queries: list[str]
    expanded_terms: list[str] = field(default_factory=list)


class QueryProcessor:
    """Lightweight query processing: follow-up resolution, compound decomposition, conservative expansion."""

    _FOLLOWUP_RE = re.compile(
        r"\b(it|its|that|this|they|them|their|those|same|also|and what|what about|how about)\b",
        re.IGNORECASE,
    )

    def resolve_follow_up(self, query: str, history: list[str] | None = None) -> str:
        q = query.strip()
        if not history:
            return q
        tokens = tokenize(q)
        if self._FOLLOWUP_RE.search(q) or len(tokens) <= 3:
            last_q = next((h.strip() for h in reversed(history) if h and h.strip()), "")
            if last_q and last_q.lower() != q.lower():
                return f"{last_q} {q}"
        return q

    def decompose_compound(self, query: str, max_subqueries: int = 3) -> list[str]:
        q = query.strip()
        # Split on explicit multiple questions or strong clause boundaries
        if q.count("?") >= 2:
            parts = [p.strip() + "?" for p in q.split("?") if len(p.strip()) >= 8]
            if len(parts) >= 2:
                return parts[:max_subqueries]

        split_match = re.split(
            r"\s*(?:;|\band\s+(?:what|how|when|where|who|which)\b)\s*",
            q,
            flags=re.IGNORECASE,
        )
        if len(split_match) >= 2 and all(len(tokenize(p)) >= 2 for p in split_match):
            return [p.strip() for p in split_match[:max_subqueries]]

        return [q]

    def expand_conservative(self, query: str) -> tuple[str, list[str]]:
        base_tokens = tokenize(query)
        extra: list[str] = []
        for tok in base_tokens:
            for syn in _GENERAL_EXPANSIONS.get(tok, []):
                for st in tokenize(syn):
                    if st not in base_tokens and st not in extra:
                        extra.append(st)
        expanded = f"{query} {' '.join(extra[:8])}".strip() if extra else query
        return expanded, extra[:8]

    def process(self, query: str, history: list[str] | None = None, max_subqueries: int = 3) -> ProcessedQuery:
        raw_q = query.strip()
        ctx_q = self.resolve_follow_up(raw_q, history)
        subs = self.decompose_compound(raw_q, max_subqueries=max_subqueries)
        if len(subs) == 1 and ctx_q != raw_q:
            subs = [ctx_q]
        return ProcessedQuery(
            original_query=raw_q,
            contextualized_query=ctx_q,
            sub_queries=subs,
        )


class DocumentScopeResolver:
    """Resolve single-doc, multi-doc, or collection scopes strictly to Ready documents."""

    def resolve(
        self,
        db_path: str,
        scope_type: str = "multiple",
        document_ids: list[str] | None = None,
        collection_id: str | None = None,
    ) -> list[dict[str, str]]:
        target_ids: list[str] = []
        with db_session(db_path) as con:
            if scope_type == "collection" and collection_id:
                rows = con.execute(
                    """
                    SELECT d.document_id, d.filename
                    FROM collection_documents cd
                    JOIN documents d ON d.document_id = cd.document_id
                    WHERE cd.collection_id = ? AND (d.status IS NULL OR d.status = 'Ready')
                    ORDER BY d.created_at DESC
                    """,
                    (collection_id,),
                ).fetchall()
                return [{"document_id": r[0], "filename": r[1]} for r in rows]

            if document_ids:
                target_ids = list(dict.fromkeys(d for d in document_ids if d))
                if not target_ids:
                    return []
                placeholders = ",".join("?" for _ in target_ids)
                rows = con.execute(
                    f"""
                    SELECT document_id, filename
                    FROM documents
                    WHERE document_id IN ({placeholders})
                      AND (status IS NULL OR status = 'Ready')
                    """,
                    tuple(target_ids),
                ).fetchall()
                by_id = {r[0]: r[1] for r in rows}
                return [
                    {"document_id": did, "filename": by_id[did]}
                    for did in target_ids
                    if did in by_id
                ]

        return []


class PassageReranker:
    """CPU-friendly rule-based reranker using lexical, semantic, structural, and entity signals."""

    _TABLE_INTENT_RE = re.compile(
        r"\b(table|row|column|list|schedule|rate|price|cost|metric|tier|comparison|total)\b",
        re.IGNORECASE,
    )

    def score_candidate(
        self,
        query: str,
        query_tokens: set[str],
        chunk: dict[str, Any],
        chunk_tokens: set[str],
        cos_sim: float,
        bm25_norm: float,
        rrf_score: float,
    ) -> float:
        text = chunk.get("text", "")
        text_lower = text.lower()
        q_lower = query.lower()

        overlap = len(query_tokens & chunk_tokens) / max(1, len(query_tokens))

        # Exact phrase / bigram overlap
        phrase_boost = 0.0
        q_words = [w for w in re.findall(r"[a-z0-9]+", q_lower) if len(w) > 2]
        if len(q_words) >= 2:
            bigrams = [f"{q_words[i]} {q_words[i+1]}" for i in range(len(q_words) - 1)]
            hits = sum(1 for bg in bigrams if bg in text_lower)
            phrase_boost = min(0.14, 0.07 * hits)

        # Numbers, dates, currency matches
        q_nums = set(_NUMBER_RE.findall(q_lower))
        c_nums = set(_NUMBER_RE.findall(text_lower))
        num_boost = 0.10 if (q_nums and (q_nums & c_nums)) else 0.0

        q_dates = {d.lower() for d in _DATE_RE.findall(query)}
        c_dates = {d.lower() for d in _DATE_RE.findall(text)}
        date_boost = 0.10 if (q_dates and (q_dates & c_dates)) else 0.0

        q_curr = {c.lower().replace(" ", "") for c in _CURRENCY_RE.findall(query)}
        c_curr = {c.lower().replace(" ", "") for c in _CURRENCY_RE.findall(text)}
        curr_boost = 0.10 if (q_curr and (q_curr & c_curr)) else 0.0

        # Section heading & table header relevance
        sec_tokens = set(tokenize(chunk.get("section", "")))
        sec_boost = 0.10 if (query_tokens & sec_tokens) else 0.0

        table_headers = chunk.get("table_headers") or []
        header_tokens = set(tokenize(" ".join(str(h) for h in table_headers)))
        table_boost = 0.0
        if chunk.get("has_table"):
            if query_tokens & header_tokens:
                table_boost = 0.10
            elif self._TABLE_INTENT_RE.search(query):
                table_boost = 0.06

        combined = (
            0.42 * cos_sim
            + 0.22 * bm25_norm
            + 0.14 * overlap
            + phrase_boost
            + num_boost
            + date_boost
            + curr_boost
            + sec_boost
            + table_boost
            + 1.5 * rrf_score
        )
        return round(min(1.0, combined), 4)


def _classify_strength(score: float) -> str:
    if score >= 0.62:
        return "Strong evidence"
    if score >= 0.42:
        return "Moderate evidence"
    return "Weak evidence"


class HybridRetriever:
    """Performs per-document FAISS + BM25 + RRF search and cross-document RRF merging."""

    def __init__(self, reranker: PassageReranker | None = None) -> None:
        self.reranker = reranker or PassageReranker()

    def _search_single_doc(
        self,
        document_id: str,
        filename: str,
        query: str,
        cfg: RetrievalConfig,
        query_vec: np.ndarray | None = None,
    ) -> list[dict[str, Any]]:
        doc_index, doc_chunks = load_document_index(document_id)
        if doc_index is None or not doc_chunks:
            return []

        bm25_idx = load_or_build_bm25_index(document_id, doc_chunks)
        cand_k = min(max(cfg.per_doc_candidates, cfg.top_k * 2), len(doc_chunks))

        q_vec = query_vec if query_vec is not None else np.array(get_embedding(query), dtype="float32")
        q_norm = float(np.linalg.norm(q_vec)) or 1.0
        _, faiss_indices = doc_index.search(np.array([q_vec]), cand_k)
        sem_rank = {
            int(idx): r
            for r, idx in enumerate(faiss_indices[0])
            if 0 <= int(idx) < len(doc_chunks)
        }

        q_tokens = tokenize(query)
        bm25_raw = bm25_idx.score(q_tokens)
        max_bm25 = max(bm25_raw) if bm25_raw and max(bm25_raw) > 0 else 1.0
        bm25_order = sorted(range(len(doc_chunks)), key=lambda i: bm25_raw[i], reverse=True)[:cand_k]
        bm25_rank = {idx: r for r, idx in enumerate(bm25_order) if bm25_raw[idx] > 0}

        pool = set(sem_rank.keys()) | set(bm25_rank.keys())
        if not pool:
            pool = set(range(min(cfg.top_k, len(doc_chunks))))

        q_token_set = set(q_tokens)
        candidates: list[dict[str, Any]] = []
        for idx in pool:
            chunk = doc_chunks[idx]
            c_vec = doc_index.reconstruct(int(idx))
            c_norm = float(np.linalg.norm(c_vec)) or 1.0
            cos_sim = max(0.0, min(1.0, float(np.dot(q_vec, c_vec) / (q_norm * c_norm))))
            bm25_norm = bm25_raw[idx] / max_bm25
            rrf = (
                (1.0 / (cfg.rrf_k + sem_rank[idx]) if idx in sem_rank else 0.0)
                + (1.0 / (cfg.rrf_k + bm25_rank[idx]) if idx in bm25_rank else 0.0)
            )
            chunk_tokens = set(bm25_idx.doc_tokens[idx]) if idx < len(bm25_idx.doc_tokens) else set(tokenize(chunk.get("text", "")))
            rerank = self.reranker.score_candidate(
                query=query,
                query_tokens=q_token_set,
                chunk=chunk,
                chunk_tokens=chunk_tokens,
                cos_sim=cos_sim,
                bm25_norm=bm25_norm,
                rrf_score=rrf,
            )

            chunk_id = chunk.get("chunk_id") or f"{document_id}_c{chunk.get('chunk_index', idx + 1)}"
            parent_id = chunk.get("parent_id") or chunk_id
            candidates.append({
                "document_id": document_id,
                "filename": filename,
                "chunk_id": chunk_id,
                "parent_id": parent_id,
                "chunk_index": chunk.get("chunk_index", idx + 1),
                "page": chunk.get("page", 1),
                "unit_label": chunk.get("unit_label") or f"Page {chunk.get('page', 1)}",
                "section": chunk.get("section", "General"),
                "has_table": bool(chunk.get("has_table", False)),
                "text": chunk.get("text", ""),
                "parent_text": chunk.get("parent_text") or chunk.get("text", ""),
                "score": round(cos_sim, 4),
                "bm25_score": round(bm25_norm, 4),
                "rerank_score": rerank,
                "strength": _classify_strength(max(cos_sim, rerank)),
            })

        candidates.sort(key=lambda x: x["rerank_score"], reverse=True)
        return candidates[:cand_k]

    def retrieve(
        self,
        docs: list[dict[str, str]],
        processed_query: ProcessedQuery,
        cfg: RetrievalConfig,
        query_processor: QueryProcessor,
    ) -> list[dict[str, Any]]:
        if not docs:
            return []

        if _SUMMARY_INTENT_RE.search(processed_query.original_query):
            summary_hits: list[dict[str, Any]] = []
            per_doc = max(2, cfg.top_k // max(1, len(docs)))
            for doc in docs:
                _, doc_chunks = load_document_index(doc["document_id"])
                if not doc_chunks:
                    continue
                n = len(doc_chunks)
                if n <= per_doc:
                    indices = list(range(n))
                else:
                    step = max(1, (n - 1) // max(1, per_doc - 1))
                    indices = sorted({0, *(min(n - 1, i * step) for i in range(per_doc)), n - 1})[:per_doc]
                for idx in indices:
                    ch = doc_chunks[idx]
                    cid = ch.get("chunk_id") or f"{doc['document_id']}_c{ch.get('chunk_index', idx + 1)}"
                    pid = ch.get("parent_id") or cid
                    summary_hits.append({
                        "document_id": doc["document_id"],
                        "filename": doc["filename"],
                        "chunk_id": cid,
                        "parent_id": pid,
                        "chunk_index": ch.get("chunk_index", idx + 1),
                        "page": ch.get("page", 1),
                        "unit_label": ch.get("unit_label") or f"Page {ch.get('page', 1)}",
                        "section": ch.get("section", "General"),
                        "has_table": bool(ch.get("has_table", False)),
                        "text": ch.get("text", ""),
                        "parent_text": ch.get("parent_text") or ch.get("text", ""),
                        "score": 0.75,
                        "bm25_score": 0.5,
                        "rerank_score": 0.75,
                        "cross_score": 0.75,
                        "strength": "Strong evidence",
                    })
            if summary_hits:
                return summary_hits[: cfg.top_k]

        merged_by_chunk: dict[str, dict[str, Any]] = {}
        cross_rrf_scores: dict[str, float] = {}

        for sub_q in processed_query.sub_queries:
            q_vec = np.array(get_embedding(sub_q), dtype="float32")
            per_doc_lists: list[list[dict[str, Any]]] = []
            for doc in docs:
                hits = self._search_single_doc(
                    doc["document_id"], doc["filename"], sub_q, cfg, query_vec=q_vec
                )
                if hits:
                    per_doc_lists.append(hits)

            # Conservative query expansion only when initial retrieval is weak
            best_initial = max(
                (lst[0]["rerank_score"] for lst in per_doc_lists if lst),
                default=0.0,
            )
            if cfg.enable_query_expansion and best_initial < cfg.weak_score_threshold:
                expanded_q, extra_terms = query_processor.expand_conservative(sub_q)
                if extra_terms:
                    processed_query.expanded_terms = extra_terms
                    exp_vec = np.array(get_embedding(expanded_q), dtype="float32")
                    per_doc_lists = []
                    for doc in docs:
                        hits = self._search_single_doc(
                            doc["document_id"], doc["filename"], expanded_q, cfg, query_vec=exp_vec
                        )
                        if hits:
                            per_doc_lists.append(hits)

            # Cross-document RRF fusion (does not force every doc to contribute)
            for doc_hits in per_doc_lists:
                for rank, item in enumerate(doc_hits):
                    cid = item["chunk_id"]
                    cross_rrf_scores[cid] = cross_rrf_scores.get(cid, 0.0) + (
                        1.0 / (cfg.rrf_k + rank)
                    )
                    existing = merged_by_chunk.get(cid)
                    if not existing or item["rerank_score"] > existing["rerank_score"]:
                        merged_by_chunk[cid] = item

        # Combine cross-doc RRF with rerank_score
        results = list(merged_by_chunk.values())
        for item in results:
            cid = item["chunk_id"]
            cross_rrf = cross_rrf_scores.get(cid, 0.0)
            item["cross_score"] = round(
                min(1.0, 0.75 * item["rerank_score"] + 15.0 * cross_rrf),
                4,
            )

        results.sort(key=lambda x: (x["cross_score"], x["rerank_score"]), reverse=True)
        return results


class EvidenceSelector:
    """Applies adaptive thresholds, deduplication, and evidence sufficiency checks."""

    def select(
        self,
        query: str,
        candidates: list[dict[str, Any]],
        cfg: RetrievalConfig,
    ) -> tuple[list[dict[str, Any]], bool]:
        if not candidates:
            return [], False

        top_score = candidates[0]["rerank_score"]
        cutoff = max(cfg.min_rerank_score, top_score * cfg.adaptive_ratio)

        selected: list[dict[str, Any]] = []
        seen_token_sets: list[set[str]] = []

        for cand in candidates:
            if cand["rerank_score"] < cutoff and len(selected) >= 1:
                continue
            if cand["rerank_score"] < cfg.min_rerank_score:
                continue

            c_tokens = set(tokenize(cand["text"]))
            is_dup = False
            for prev_tokens in seen_token_sets:
                union = len(c_tokens | prev_tokens)
                if union > 0 and (len(c_tokens & prev_tokens) / union) >= cfg.dedupe_jaccard_threshold:
                    is_dup = True
                    break
            if is_dup:
                continue

            seen_token_sets.append(c_tokens)
            selected.append(cand)
            if len(selected) >= cfg.top_k:
                break

        if not selected:
            return [], False

        sufficient = self.is_sufficient(query, selected)
        return selected, sufficient

    def is_sufficient(self, query: str, selected: list[dict[str, Any]]) -> bool:
        """Separate sufficiency check: high similarity alone does not guarantee query terms are supported."""
        if not selected:
            return False
        if _SUMMARY_INTENT_RE.search(query):
            return True
        best = selected[0]
        if best["rerank_score"] < 0.25 and best["score"] < 0.25:
            return False

        q_tokens = set(tokenize(query))
        if not q_tokens:
            return best["rerank_score"] >= 0.30

        combined_text = " ".join(s.get("parent_text") or s["text"] for s in selected)
        combined_lower = combined_text.lower()
        combined_tokens = set(tokenize(combined_lower))
        overlap_ratio = len(q_tokens & combined_tokens) / len(q_tokens)

        if overlap_ratio == 0.0 and best["score"] < 0.48:
            return False

        # Anti-hallucination anchor check: if query names specific entities/acronyms/numbers
        # (e.g. 'Antarctica', 'HIPAA', 'Kubernetes', '$999'), require at least one anchor or high overlap.
        # Extract non-initial capitalized words/acronyms & numbers from query
        q_stripped = re.sub(r"^\s*[A-Z][a-z]+\b", "", query.strip())
        specific_anchors = {
            w.lower()
            for w in re.findall(r"\b(?:[A-Z]{2,8}|[A-Z][a-z]{2,})\b", q_stripped)
            if w.lower() not in {"what", "which", "when", "where", "who", "how", "compare", "list", "confirm"}
        }
        q_nums = set(_NUMBER_RE.findall(query.lower()))

        if specific_anchors:
            anchor_hits = sum(1 for a in specific_anchors if a in combined_lower)
            if anchor_hits == 0 and overlap_ratio < 0.55:
                return False

        if q_nums and overlap_ratio < 0.35:
            if not (q_nums & set(_NUMBER_RE.findall(combined_lower))):
                return False

        return True


class ContextBuilder:
    """Hydrates parent context, deduplicates parents, and enforces context character limits."""

    def build(
        self,
        selected: list[dict[str, Any]],
        cfg: RetrievalConfig,
    ) -> tuple[str, list[dict[str, Any]]]:
        context_blocks: list[str] = []
        citations: list[dict[str, Any]] = []
        seen_parents: set[str] = set()
        used_chars = 0

        for item in selected:
            pid = item["parent_id"]
            if cfg.hydrate_parents and pid not in seen_parents:
                body = item.get("parent_text") or item["text"]
                seen_parents.add(pid)
            elif pid in seen_parents:
                # Parent already hydrated; still record citation without duplicating full parent block
                body = ""
            else:
                body = item["text"]

            if body:
                header = f"[Document: {item['filename']} | {item['unit_label']} | Section: {item['section']}]"
                block = f"{header}\n{body}"
                if used_chars + len(block) > cfg.max_context_chars and context_blocks:
                    remaining = cfg.max_context_chars - used_chars
                    if remaining > 220:
                        context_blocks.append(block[:remaining].rsplit(" ", 1)[0] + "...")
                    break
                context_blocks.append(block)
                used_chars += len(block) + 2

            snippet = item["text"][:320].strip()
            if len(item["text"]) > 320:
                snippet += "..."
            citations.append({
                "document_id": item["document_id"],
                "filename": item["filename"],
                "page": item["page"],
                "unit_label": item["unit_label"],
                "section": item["section"],
                "chunk_id": item["chunk_id"],
                "has_table": item["has_table"],
                "snippet": snippet,
                "score": item["rerank_score"],
                "strength": item["strength"],
            })

        return "\n\n".join(context_blocks), citations


@dataclass
class RetrievalResult:
    query: str
    contextualized_query: str
    sub_queries: list[str]
    expanded_terms: list[str]
    document_ids: list[str]
    sufficient: bool
    context_text: str
    citations: list[dict[str, Any]]
    evidence: list[dict[str, Any]]


class RetrievalEngine:
    """Unified RAG retrieval engine used by single-doc, multi-doc, and collection chat."""

    def __init__(self, default_config: RetrievalConfig | None = None) -> None:
        self.default_config = default_config or RetrievalConfig()
        self.query_processor = QueryProcessor()
        self.scope_resolver = DocumentScopeResolver()
        self.retriever = HybridRetriever()
        self.selector = EvidenceSelector()
        self.context_builder = ContextBuilder()

    def search(
        self,
        db_path: str,
        query: str,
        scope_type: str = "multiple",
        document_ids: list[str] | None = None,
        collection_id: str | None = None,
        history: list[str] | None = None,
        cfg: RetrievalConfig | None = None,
    ) -> RetrievalResult:
        active_cfg = cfg or self.default_config
        processed = self.query_processor.process(
            query, history=history, max_subqueries=active_cfg.max_subqueries
        )
        docs = self.scope_resolver.resolve(
            db_path,
            scope_type=scope_type,
            document_ids=document_ids,
            collection_id=collection_id,
        )
        if not docs:
            return RetrievalResult(
                query=processed.original_query,
                contextualized_query=processed.contextualized_query,
                sub_queries=processed.sub_queries,
                expanded_terms=[],
                document_ids=[],
                sufficient=False,
                context_text="",
                citations=[],
                evidence=[],
            )

        candidates = self.retriever.retrieve(docs, processed, active_cfg, self.query_processor)
        selected, sufficient = self.selector.select(
            processed.contextualized_query, candidates, active_cfg
        )
        context_text, citations = self.context_builder.build(selected, active_cfg)

        return RetrievalResult(
            query=processed.original_query,
            contextualized_query=processed.contextualized_query,
            sub_queries=processed.sub_queries,
            expanded_terms=processed.expanded_terms,
            document_ids=[d["document_id"] for d in docs],
            sufficient=sufficient,
            context_text=context_text,
            citations=citations,
            evidence=selected,
        )


retrieval_engine = RetrievalEngine()
