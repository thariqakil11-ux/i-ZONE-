"""Persistent per-document BM25 lexical index stored as JSON."""
from __future__ import annotations

import json
import math
import os
import re
from collections import OrderedDict
from dataclasses import dataclass

from config import config

_BM25_CACHE: OrderedDict[str, "BM25Index"] = OrderedDict()

STOPWORDS = frozenset({
    "the", "a", "an", "is", "are", "was", "were", "what", "when", "where", "which",
    "who", "whom", "whose", "why", "how", "if", "in", "on", "at", "to", "for", "of",
    "and", "or", "with", "by", "from", "that", "this", "these", "those", "it", "its",
    "they", "them", "their", "do", "does", "did", "be", "been", "being", "have", "has",
    "had", "about", "there", "any", "can", "could", "will", "would", "should", "may",
    "might", "must", "as", "into", "than", "then", "also", "only", "such", "more",
})


def tokenize(text: str) -> list[str]:
    """Tokenize text into lowercase alphanumeric terms, keeping numbers and excluding stopwords."""
    if not text:
        return []
    return [
        t
        for t in re.findall(r"[a-z0-9]+", text.lower())
        if (len(t) > 1 or t.isdigit()) and t not in STOPWORDS
    ]


@dataclass
class BM25Index:
    """In-memory and JSON-serializable BM25 index for a single document."""

    doc_tokens: list[list[str]]
    df: dict[str, int]
    avgdl: float

    @classmethod
    def from_chunks(cls, chunks: list[dict]) -> "BM25Index":
        doc_tokens = [
            tokenize(f"{c.get('section', '')} {c.get('text', '')}")
            for c in chunks
        ]
        n_docs = len(doc_tokens)
        df: dict[str, int] = {}
        total_len = 0
        for toks in doc_tokens:
            total_len += len(toks)
            for t in set(toks):
                df[t] = df.get(t, 0) + 1
        avgdl = total_len / max(1, n_docs)
        return cls(doc_tokens=doc_tokens, df=df, avgdl=avgdl)

    def score(self, query_tokens: list[str], k1: float = 1.5, b: float = 0.75) -> list[float]:
        n_docs = len(self.doc_tokens)
        if n_docs == 0 or not query_tokens:
            return [0.0] * n_docs

        scores: list[float] = []
        for toks in self.doc_tokens:
            dl = len(toks)
            if dl == 0:
                scores.append(0.0)
                continue
            tf: dict[str, int] = {}
            for t in toks:
                tf[t] = tf.get(t, 0) + 1
            s = 0.0
            for qt in query_tokens:
                freq = tf.get(qt)
                if not freq:
                    continue
                df_q = self.df.get(qt, 0)
                idf = math.log(1.0 + (n_docs - df_q + 0.5) / (df_q + 0.5))
                denom = freq + k1 * (1.0 - b + b * (dl / max(1.0, self.avgdl)))
                s += idf * (freq * (k1 + 1.0)) / max(1e-9, denom)
            scores.append(s)
        return scores

    def save(self, path: str) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(
                {"doc_tokens": self.doc_tokens, "df": self.df, "avgdl": self.avgdl},
                f,
                ensure_ascii=False,
            )

    @classmethod
    def load(cls, path: str) -> "BM25Index":
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return cls(
            doc_tokens=data.get("doc_tokens", []),
            df=data.get("df", {}),
            avgdl=float(data.get("avgdl", 1.0)),
        )


def bm25_path(document_id: str) -> str:
    return os.path.join(config.bm25_dir, f"{document_id}.json")


def save_bm25_index(document_id: str, chunks: list[dict]) -> BM25Index:
    idx = BM25Index.from_chunks(chunks)
    idx.save(bm25_path(document_id))
    return idx


def load_or_build_bm25_index(document_id: str, chunks: list[dict]) -> BM25Index:
    if document_id in _BM25_CACHE:
        cached = _BM25_CACHE[document_id]
        if len(cached.doc_tokens) == len(chunks):
            _BM25_CACHE.move_to_end(document_id)
            return cached

    path = bm25_path(document_id)
    if os.path.exists(path):
        try:
            idx = BM25Index.load(path)
            if len(idx.doc_tokens) == len(chunks):
                _cache_bm25(document_id, idx)
                return idx
        except Exception:
            pass
    idx = BM25Index.from_chunks(chunks)
    try:
        idx.save(path)
    except Exception:
        pass
    _cache_bm25(document_id, idx)
    return idx


def _cache_bm25(document_id: str, idx: BM25Index) -> None:
    _BM25_CACHE[document_id] = idx
    _BM25_CACHE.move_to_end(document_id)
    raw_max = getattr(config, "max_cached_doc_indexes", 6)
    max_items = max(1, raw_max) if isinstance(raw_max, int) else 6
    while len(_BM25_CACHE) > max_items:
        _BM25_CACHE.popitem(last=False)


def get_bm25_cache_size() -> int:
    return len(_BM25_CACHE)


def clear_bm25_cache() -> None:
    _BM25_CACHE.clear()


def delete_bm25_index(document_id: str) -> None:
    _BM25_CACHE.pop(document_id, None)
    path = bm25_path(document_id)
    if os.path.exists(path):
        os.remove(path)
