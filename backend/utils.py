from collections import OrderedDict
import difflib
import json
import math
import os
import re
import fitz
import faiss
import numpy as np
import requests

from config import config

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", config.ollama_base_url)
DATA_DIR = os.getenv("DATA_DIR", config.data_dir)
INDEX_DIR = os.path.join(DATA_DIR, "indexes")
CHUNKS_DIR = os.path.join(DATA_DIR, "chunks")
os.makedirs(INDEX_DIR, exist_ok=True)
os.makedirs(CHUNKS_DIR, exist_ok=True)

_session = requests.Session()
_doc_index_cache: OrderedDict[str, tuple] = OrderedDict()
_query_embed_cache: OrderedDict[str, list[float]] = OrderedDict()


def _cache_doc_index(document_id: str, doc_index, doc_chunks) -> None:
    _doc_index_cache[document_id] = (doc_index, doc_chunks)
    if isinstance(_doc_index_cache, OrderedDict):
        _doc_index_cache.move_to_end(document_id)
        max_items = 2 if config.low_ram_mode else max(1, config.max_cached_doc_indexes)
        while len(_doc_index_cache) > max_items:
            _doc_index_cache.popitem(last=False)


def get_cache_stats() -> dict:
    return {
        "doc_indexes_cached": len(_doc_index_cache),
        "max_doc_indexes": 2 if config.low_ram_mode else config.max_cached_doc_indexes,
        "query_embeddings_cached": len(_query_embed_cache),
    }


def clear_all_caches() -> None:
    _doc_index_cache.clear()
    _query_embed_cache.clear()

chunks_store = []
index = None
already_indexed = False


_ocr_engine = None


def _get_ocr_engine():
    global _ocr_engine
    if _ocr_engine is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
            _ocr_engine = RapidOCR()
        except Exception as e:
            print(f"[WARN] RapidOCR unavailable: {e}")
            _ocr_engine = False
    return _ocr_engine if _ocr_engine is not False else None


def _ocr_page(page) -> str:
    """Run offline RapidOCR on a scanned/image PDF page."""
    engine = _get_ocr_engine()
    if engine is None:
        return ""
    try:
        pix = page.get_pixmap(dpi=180)
        img_bytes = pix.tobytes("png")
        result, _ = engine(img_bytes)
        if not result:
            return ""
        return "\n".join(item[1] for item in result if len(item) >= 2 and item[1])
    except Exception as e:
        print(f"[WARN] OCR failed on page {page.number + 1}: {e}")
        return ""


def _table_to_markdown(table_rows: list[list]) -> str:
    if not table_rows:
        return ""
    cleaned = [[re.sub(r"\s+", " ", str(cell or "")).strip() for cell in row] for row in table_rows]
    cleaned = [row for row in cleaned if any(row)]
    if not cleaned:
        return ""
    col_count = max(len(r) for r in cleaned)
    norm = [r + [""] * (col_count - len(r)) for r in cleaned]
    header = "| " + " | ".join(norm[0]) + " |"
    sep = "| " + " | ".join("---" for _ in range(col_count)) + " |"
    body = ["| " + " | ".join(r) + " |" for r in norm[1:]]
    return "\n".join([header, sep] + body)


def _rect_overlaps(b1, b2, tol=4.0) -> bool:
    return not (b1[2] < b2[0] + tol or b1[0] > b2[2] - tol or b1[3] < b2[1] + tol or b1[1] > b2[3] - tol)


def _sort_blocks_multicolumn(blocks: list[tuple], page_width: float) -> list[tuple]:
    """Order text blocks left-column-first when a multi-column layout is detected."""
    if len(blocks) < 3 or page_width <= 0:
        return sorted(blocks, key=lambda b: (round(b[1], 1), round(b[0], 1)))

    mid = page_width * 0.5
    left = [b for b in blocks if b[2] <= mid + page_width * 0.04]
    right = [b for b in blocks if b[0] >= mid - page_width * 0.04 and b not in left]
    spanning = [b for b in blocks if b not in left and b not in right]

    if len(left) >= 2 and len(right) >= 2:
        spanning_top = sorted([b for b in spanning if b[1] < min(x[1] for x in left + right)], key=lambda b: b[1])
        spanning_bot = sorted([b for b in spanning if b not in spanning_top], key=lambda b: b[1])
        left_sorted = sorted(left, key=lambda b: (round(b[1], 1), round(b[0], 1)))
        right_sorted = sorted(right, key=lambda b: (round(b[1], 1), round(b[0], 1)))
        return spanning_top + left_sorted + right_sorted + spanning_bot

    return sorted(blocks, key=lambda b: (round(b[1], 1), round(b[0], 1)))


def _norm_margin_line(text: str) -> str:
    return re.sub(r"\d+", "#", re.sub(r"\s+", " ", text).strip().lower())


# -------- PDF TEXT EXTRACTION --------
def extract_pages(pdf_path):
    """Extract structured pages with tables, multi-column ordering, header/footer removal, and OCR fallback."""
    doc = fitz.open(pdf_path)
    num_pages = len(doc)
    raw_pages = []
    margin_counts = {}

    for page_idx, page in enumerate(doc, start=1):
        p_height = float(page.rect.height or 792.0)
        p_width = float(page.rect.width or 612.0)

        # 1. Detect tables via PyMuPDF
        table_blocks = []
        table_bboxes = []
        try:
            tables = page.find_tables()
            for tbl in getattr(tables, "tables", []):
                md = _table_to_markdown(tbl.extract())
                if md:
                    table_blocks.append((tbl.bbox[1], md))
                    table_bboxes.append(tbl.bbox)
        except Exception:
            pass

        # 2. Extract non-table text blocks
        blocks = [
            b for b in page.get_text("blocks")
            if len(b) >= 7 and b[6] == 0 and (b[4] or "").strip()
            and not any(_rect_overlaps(b[:4], tb) for tb in table_bboxes)
        ]

        # Track candidate headers/footers across multi-page documents
        if num_pages >= 2:
            for b in blocks:
                if b[1] < p_height * 0.08 or b[3] > p_height * 0.92:
                    key = _norm_margin_line(b[4])
                    if 2 <= len(key) <= 90:
                        margin_counts[key] = margin_counts.get(key, 0) + 1

        raw_pages.append({
            "page": page_idx,
            "width": p_width,
            "height": p_height,
            "blocks": blocks,
            "tables": table_blocks,
        })

    # Identify repeating headers/footers
    repeating_margins = {
        k for k, cnt in margin_counts.items()
        if num_pages >= 2 and cnt >= max(2, num_pages // 2)
    }

    pages = []
    for rp in raw_pages:
        p_height = rp["height"]
        filtered_blocks = []
        for b in rp["blocks"]:
            is_margin = b[1] < p_height * 0.08 or b[3] > p_height * 0.92
            if is_margin and _norm_margin_line(b[4]) in repeating_margins:
                continue
            filtered_blocks.append(b)

        ordered_blocks = _sort_blocks_multicolumn(filtered_blocks, rp["width"])
        text_parts = [(b[1], re.sub(r"\n{2,}", "\n", b[4].strip())) for b in ordered_blocks]

        # Interleave tables by vertical position or append if multi-column
        combined_segments = []
        for _, txt in text_parts:
            combined_segments.append({"type": "text", "content": txt})
        for _, md in rp["tables"]:
            combined_segments.append({"type": "table", "content": md})

        full_text = "\n\n".join(seg["content"] for seg in combined_segments).strip()

        # 3. OCR fallback for scanned/image-only pages
        used_ocr = False
        if len(full_text) < 25:
            ocr_txt = _ocr_page(doc[rp["page"] - 1]).strip()
            if ocr_txt:
                full_text = ocr_txt
                combined_segments = [{"type": "text", "content": ocr_txt}]
                used_ocr = True

        if full_text:
            pages.append({
                "page": rp["page"],
                "text": full_text,
                "segments": combined_segments,
                "ocr": used_ocr,
            })

    return pages


def extract_text(pdf_path):
    pages = extract_pages(pdf_path)
    return "\n\n".join(p["text"] for p in pages)


# -------- CHUNKING --------
def chunk_text(text, chunk_size=1500):
    chunks = [text[i:i+chunk_size] for i in range(0, len(text), chunk_size)]
    return chunks


def _is_heading(line: str) -> bool:
    s = line.strip()
    if not s or len(s) > 90:
        return False
    if re.match(r"^(?:SECTION\s+\d+|CHAPTER\s+\d+|\d+(?:\.\d+)*\s+[A-Z]|#{1,3}\s+)", s):
        return True
    return s.isupper() and 2 <= len(s.split()) <= 10


def chunk_pages(pages, chunk_size=1500):
    """Page-aware and section-aware chunking that preserves tables intact."""
    structured = []
    chunk_idx = 1
    current_section = "General"

    for p in pages:
        page_num = p["page"]
        segments = p.get("segments") or [{"type": "text", "content": p.get("text", "")}]
        buffer = ""

        def flush_buffer(has_table=False):
            nonlocal buffer, chunk_idx
            text_out = buffer.strip()
            if text_out:
                structured.append({
                    "chunk_index": chunk_idx,
                    "page": page_num,
                    "section": current_section,
                    "has_table": has_table,
                    "text": text_out,
                })
                chunk_idx += 1
            buffer = ""

        for seg in segments:
            content = seg["content"].strip()
            if not content:
                continue

            if seg["type"] == "table":
                # Keep tables atomic: attach to buffer if fits, otherwise flush and emit intact
                if buffer and len(buffer) + len(content) + 2 <= chunk_size:
                    buffer = f"{buffer}\n\n{content}"
                    flush_buffer(has_table=True)
                else:
                    flush_buffer(has_table=False)
                    structured.append({
                        "chunk_index": chunk_idx,
                        "page": page_num,
                        "section": current_section,
                        "has_table": True,
                        "text": content,
                    })
                    chunk_idx += 1
                continue

            # Split prose by lines/paragraphs to respect section headings
            for line in content.split("\n"):
                if _is_heading(line):
                    if len(buffer) > 250:
                        flush_buffer(has_table=False)
                    current_section = line.strip()

                if len(buffer) + len(line) + 1 > chunk_size:
                    flush_buffer(has_table=False)
                    # If single line exceeds chunk_size, slice cleanly
                    if len(line) > chunk_size:
                        for i in range(0, len(line), chunk_size):
                            piece = line[i:i + chunk_size].strip()
                            if piece:
                                structured.append({
                                    "chunk_index": chunk_idx,
                                    "page": page_num,
                                    "section": current_section,
                                    "has_table": False,
                                    "text": piece,
                                })
                                chunk_idx += 1
                        continue
                buffer = f"{buffer}\n{line}" if buffer else line

        flush_buffer(has_table=False)

    return structured


# -------- BATCHING --------
def select_chunks(chunks):
    if len(chunks) <= 30:
        return chunks

    selected = []

    # beginning
    selected += chunks[:10]

    # middle
    mid = len(chunks) // 2
    selected += chunks[mid - 5:mid + 5]

    # end
    selected += chunks[-10:]

    return dedupe_chunks(selected)


def dedupe_chunks(chunks):
    seen = set()
    unique = []

    for chunk in chunks:
        if chunk in seen:
            continue
        seen.add(chunk)
        unique.append(chunk)

    return unique


def create_batches(chunks, batch_size=6):
    return [chunks[i:i+batch_size] for i in range(0, len(chunks), batch_size)]


def select_high_signal_chunks(chunks, max_chunks=24):
    """Combine structural sampling with semantic hits for large 30-50+ page PDFs."""
    if len(chunks) <= max_chunks:
        return chunks

    structural = select_chunks(chunks)
    semantic = []
    if index is not None and chunks_store:
        try:
            semantic = search(
                "risks penalties deadlines SLA termination payment scope",
                top_k=min(6, len(chunks_store)),
            )
        except Exception:
            semantic = []

    combined = dedupe_chunks(structural + semantic)
    return combined[:max_chunks]


# -------- OLLAMA EMBEDDINGS --------
def get_embedding(text):
    key = (text or "").strip()
    if key in _query_embed_cache:
        _query_embed_cache.move_to_end(key)
        return _query_embed_cache[key]
    try:
        keep_alive = 0 if config.low_ram_mode else config.ollama_embed_keep_alive
        response = _session.post(
            f"{OLLAMA_BASE_URL}/api/embed",
            json={
                "model": config.embedding_model,
                "input": text,
                "keep_alive": keep_alive,
            },
            timeout=30,
        )
        if response.ok:
            embs = response.json().get("embeddings")
            if embs and isinstance(embs, list):
                vec = embs[0]
                _query_embed_cache[key] = vec
                _query_embed_cache.move_to_end(key)
                while len(_query_embed_cache) > max(1, config.max_cached_query_embeddings):
                    _query_embed_cache.popitem(last=False)
                return vec

        # Legacy Ollama fallback
        response = _session.post(
            f"{OLLAMA_BASE_URL}/api/embeddings",
            json={
                "model": config.embedding_model,
                "prompt": text,
                "keep_alive": keep_alive,
            },
            timeout=30,
        )
        vec = response.json()["embedding"]
        _query_embed_cache[key] = vec
        _query_embed_cache.move_to_end(key)
        while len(_query_embed_cache) > max(1, config.max_cached_query_embeddings):
            _query_embed_cache.popitem(last=False)
        return vec
    except Exception as e:
        print(f"[ERROR] Embedding failed: {e}")
        return [0.0] * 768  # fallback


def get_embeddings_batch(texts):
    """Embed all chunks in a single Ollama /api/embed request when supported."""
    if not texts:
        return []
    try:
        response = _session.post(
            f"{OLLAMA_BASE_URL}/api/embed",
            json={
                "model": "nomic-embed-text",
                "input": texts,
                "keep_alive": 0
            },
            timeout=60
        )
        response.raise_for_status()
        embeddings = response.json().get("embeddings")
        if embeddings and len(embeddings) == len(texts):
            return embeddings
    except Exception as e:
        print(f"[WARN] Batch embed fallback to sequential: {e}")
    return [get_embedding(t) for t in texts]


# -------- CREATE INDEX --------
def create_index(chunks):
    global index, chunks_store, already_indexed

    if already_indexed:
        print("Already indexed, skipping...")
        return

    chunks_store = chunks
    embeddings = get_embeddings_batch(chunks)

    embeddings = np.array(embeddings).astype("float32")

    dimension = embeddings.shape[1]
    index = faiss.IndexFlatL2(dimension)
    index.add(embeddings)

    already_indexed = True


def reset_index():
    global index, chunks_store, already_indexed
    index = None
    chunks_store = []
    already_indexed = False
    print("Index reset complete.")


# -------- SEARCH --------
def search(query, top_k=2):
    query_embedding = np.array([get_embedding(query)]).astype("float32")
    distances, indices = index.search(query_embedding, top_k)

    return [chunks_store[i] for i in indices[0]]


# -------- PER-DOCUMENT PERSISTENT FAISS INDEXES --------
def _index_path(document_id: str) -> str:
    return os.path.join(INDEX_DIR, f"{document_id}.faiss")


def _chunks_path(document_id: str) -> str:
    return os.path.join(CHUNKS_DIR, f"{document_id}.json")


def create_document_index(document_id: str, chunks) -> tuple[int, int]:
    """Build and persist a dedicated FAISS index + structured chunks for a single document_id."""
    if not chunks:
        return 0, 0

    normalized_chunks = [
        c if isinstance(c, dict) else {"chunk_index": idx + 1, "page": 1, "text": str(c)}
        for idx, c in enumerate(chunks)
    ]
    texts = [c["text"] for c in normalized_chunks]

    embeddings = np.array(get_embeddings_batch(texts)).astype("float32")
    dimension = int(embeddings.shape[1])
    doc_index = faiss.IndexFlatL2(dimension)
    doc_index.add(embeddings)

    faiss.write_index(doc_index, _index_path(document_id))
    with open(_chunks_path(document_id), "w", encoding="utf-8") as f:
        json.dump(normalized_chunks, f, ensure_ascii=False)

    try:
        from bm25_store import save_bm25_index
        save_bm25_index(document_id, normalized_chunks)
    except Exception as e:
        print(f"[WARN] BM25 persistence failed for {document_id}: {e}")

    _cache_doc_index(document_id, doc_index, normalized_chunks)
    return len(normalized_chunks), dimension


def load_document_index(document_id: str):
    """Load a document's FAISS index and chunks from bounded LRU cache or disk."""
    if document_id in _doc_index_cache:
        if isinstance(_doc_index_cache, OrderedDict):
            _doc_index_cache.move_to_end(document_id)
        return _doc_index_cache[document_id]

    idx_path = _index_path(document_id)
    chk_path = _chunks_path(document_id)
    if not os.path.exists(idx_path) or not os.path.exists(chk_path):
        return None, None

    doc_index = faiss.read_index(idx_path)
    with open(chk_path, "r", encoding="utf-8") as f:
        raw_chunks = json.load(f)

    doc_chunks = [
        c if isinstance(c, dict) else {"chunk_index": idx + 1, "page": 1, "text": str(c)}
        for idx, c in enumerate(raw_chunks)
    ]
    _cache_doc_index(document_id, doc_index, doc_chunks)
    return doc_index, doc_chunks


def _classify_strength(score: float) -> str:
    if score >= 0.62:
        return "Strong evidence"
    if score >= 0.42:
        return "Moderate evidence"
    return "Weak evidence"


# -------- INTELLIGENT RETRIEVAL ENGINE (HYBRID BM25 + FAISS + EXPANSION + RERANK) --------
_STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "were", "what", "when", "where", "which",
    "who", "how", "if", "in", "on", "at", "to", "for", "of", "and", "or", "with",
    "by", "from", "that", "this", "it", "they", "them", "do", "does", "did", "be",
    "about", "happens", "happen", "there", "any", "can", "will", "would", "should",
}

_EXPANSION_MAP = {
    "fail": ["termination", "penalty", "breach", "default", "delay", "liability", "deadline"],
    "fails": ["termination", "penalty", "breach", "default", "delay", "liability", "deadline"],
    "failure": ["termination", "penalty", "breach", "default", "delay", "liability"],
    "deliver": ["delivery", "milestone", "deadline", "schedule", "penalty", "timeline", "sla"],
    "delivery": ["deliver", "milestone", "deadline", "schedule", "penalty", "late"],
    "late": ["penalty", "delay", "deadline", "termination", "fee"],
    "penalty": ["fine", "liquidated damages", "fee credit", "late", "breach", "termination"],
    "terminate": ["termination", "notice", "breach", "blacklisting", "cancel"],
    "termination": ["terminate", "notice", "breach", "blacklisting", "default"],
    "deadline": ["due date", "timeline", "milestone", "schedule", "completion", "date"],
    "due": ["deadline", "date", "schedule", "payment", "milestone"],
    "pay": ["payment", "invoice", "fee", "cost", "budget", "net", "amount"],
    "cost": ["price", "budget", "fee", "amount", "payment", "deliverable"],
    "security": ["encryption", "compliance", "iso", "soc2", "residency", "breach"],
    "data": ["residency", "privacy", "encryption", "servers", "gdpr", "breach"],
    "sla": ["uptime", "guarantee", "credit", "penalty", "availability"],
}


def _tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if len(t) > 1 and t not in _STOPWORDS]


def contextualize_query(query: str, previous_queries: list[str] | None = None) -> str:
    """Resolve follow-up queries using recent question context."""
    q = query.strip()
    if not previous_queries:
        return q
    tokens = _tokenize(q)
    has_followup_cue = bool(
        re.search(r"\b(it|that|this|they|them|those|same|also|and what|what about)\b", q.lower())
        or len(tokens) <= 3
    )
    if has_followup_cue:
        last_q = previous_queries[-1].strip()
        if last_q and last_q.lower() != q.lower():
            return f"{last_q} {q}"
    return q


def expand_query(query: str) -> tuple[str, list[str]]:
    """Expand query with domain-related terms to improve recall across clauses."""
    base_tokens = _tokenize(query)
    extra = []
    for tok in base_tokens:
        for syn in _EXPANSION_MAP.get(tok, []):
            for st in _tokenize(syn):
                if st not in base_tokens and st not in extra:
                    extra.append(st)
    expanded_str = f"{query} {' '.join(extra)}".strip() if extra else query
    return expanded_str, extra


def _bm25_scores(query_tokens: list[str], docs_tokens: list[list[str]], k1: float = 1.5, b: float = 0.75) -> list[float]:
    n_docs = len(docs_tokens)
    if n_docs == 0 or not query_tokens:
        return [0.0] * n_docs

    avgdl = sum(len(d) for d in docs_tokens) / max(1, n_docs)
    df = {}
    for d in docs_tokens:
        for t in set(d):
            df[t] = df.get(t, 0) + 1

    scores = []
    for d in docs_tokens:
        dl = len(d)
        tf = {}
        for t in d:
            tf[t] = tf.get(t, 0) + 1
        s = 0.0
        for qt in query_tokens:
            if qt not in tf:
                continue
            freq = tf[qt]
            idf = math.log(1.0 + (n_docs - df.get(qt, 0) + 0.5) / (df.get(qt, 0) + 0.5))
            denom = freq + k1 * (1.0 - b + b * (dl / max(1.0, avgdl)))
            s += idf * (freq * (k1 + 1.0)) / max(1e-9, denom)
        scores.append(s)
    return scores


def search_document_with_evidence(
    document_id: str,
    query: str,
    top_k: int = 4,
    previous_queries: list[str] | None = None,
) -> list[dict]:
    """Hybrid (FAISS + BM25), query-expanded, section-aware, and reranked retrieval."""
    doc_index, doc_chunks = load_document_index(document_id)
    if doc_index is None or not doc_chunks:
        return []

    ctx_query = contextualize_query(query, previous_queries)
    expanded_query, extra_terms = expand_query(ctx_query)

    # 1. Semantic FAISS retrieval (using contextualized query + expanded query)
    cand_k = min(max(top_k * 3, 8), len(doc_chunks))
    q_vec = np.array(get_embedding(ctx_query), dtype="float32")
    q_norm = float(np.linalg.norm(q_vec)) or 1.0
    _, faiss_indices = doc_index.search(np.array([q_vec]), cand_k)
    sem_rank = {int(idx): r for r, idx in enumerate(faiss_indices[0]) if 0 <= int(idx) < len(doc_chunks)}

    # 2. BM25 keyword retrieval (on section + text)
    q_tokens = _tokenize(expanded_query)
    docs_tokens = [_tokenize(f"{c.get('section', '')} {c.get('text', '')}") for c in doc_chunks]
    bm25_raw = _bm25_scores(q_tokens, docs_tokens)
    max_bm25 = max(bm25_raw) if bm25_raw and max(bm25_raw) > 0 else 1.0
    bm25_order = sorted(range(len(doc_chunks)), key=lambda i: bm25_raw[i], reverse=True)[:cand_k]
    bm25_rank = {idx: r for r, idx in enumerate(bm25_order) if bm25_raw[idx] > 0}

    # 3. Reciprocal Rank Fusion candidate pool
    pool = set(sem_rank.keys()) | set(bm25_rank.keys())
    if not pool:
        pool = set(range(min(top_k, len(doc_chunks))))

    wants_table = bool(re.search(r"\b(cost|price|pricing|table|deliverable|amount|budget|schedule|fee|due)\b", expanded_query.lower()))
    all_q_terms = set(q_tokens)

    reranked = []
    for idx in pool:
        chunk = doc_chunks[idx]
        c_vec = doc_index.reconstruct(int(idx))
        c_norm = float(np.linalg.norm(c_vec)) or 1.0
        cos_sim = max(0.0, min(1.0, float(np.dot(q_vec, c_vec) / (q_norm * c_norm))))

        bm25_norm = bm25_raw[idx] / max_bm25
        chunk_tokens = set(docs_tokens[idx])
        overlap = len(all_q_terms & chunk_tokens) / max(1, len(all_q_terms))

        sec_tokens = set(_tokenize(chunk.get("section", "")))
        sec_boost = 0.12 if (all_q_terms & sec_tokens) else 0.0
        table_boost = 0.08 if (wants_table and chunk.get("has_table")) else 0.0
        rrf = (1.0 / (60 + sem_rank[idx]) if idx in sem_rank else 0.0) + (1.0 / (60 + bm25_rank[idx]) if idx in bm25_rank else 0.0)

        final_score = min(
            1.0,
            0.46 * cos_sim + 0.24 * bm25_norm + 0.15 * overlap + sec_boost + table_boost + 1.5 * rrf,
        )

        reranked.append({
            "page": chunk.get("page", 1),
            "chunk_index": chunk.get("chunk_index", int(idx) + 1),
            "section": chunk.get("section", "General"),
            "has_table": bool(chunk.get("has_table", False)),
            "text": chunk.get("text", ""),
            "score": round(cos_sim, 3),
            "rerank_score": round(final_score, 3),
            "strength": _classify_strength(max(cos_sim, final_score)),
            "expanded_terms": extra_terms[:6],
        })

    reranked.sort(key=lambda x: x["rerank_score"], reverse=True)
    if reranked and reranked[0]["rerank_score"] >= 0.45:
        cutoff = max(0.30, reranked[0]["rerank_score"] * 0.55)
        filtered = [r for r in reranked if r["rerank_score"] >= cutoff]
        if filtered:
            return filtered[:top_k]
    return reranked[:top_k]


def search_document(document_id: str, query: str, top_k: int = 3) -> list[str]:
    """Retrieve top_k matching chunk texts from ONLY the specified document_id."""
    return [item["text"] for item in search_document_with_evidence(document_id, query, top_k=top_k)]


def delete_document_files(document_id: str):
    """Remove persisted FAISS index, BM25 index, and chunks for a deleted document."""
    _doc_index_cache.pop(document_id, None)
    for path in (_index_path(document_id), _chunks_path(document_id)):
        if os.path.exists(path):
            os.remove(path)
    try:
        from bm25_store import delete_bm25_index
        delete_bm25_index(document_id)
    except Exception:
        pass


# -------- INTELLIGENT DOCUMENT COMPARISON --------
_DATE_RE = re.compile(
    r"\b(?:\d{1,2}\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{4}"
    r"|(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{1,2},?\s+\d{4}"
    r"|\d{4}-\d{2}-\d{2}|\d{1,3}\s+(?:days?|months?|years?))\b",
    re.IGNORECASE,
)
_AMOUNT_RE = re.compile(
    r"(?:\$\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:USD|EUR|GBP|million|billion|k|M|B|/day|/month|/year))?|\b\d+(?:\.\d+)?%)",
    re.IGNORECASE,
)
_OBLIGATION_RE = re.compile(r"\b(?:shall|must|required to|responsible for|agrees to|obligated to|liable for)\b", re.IGNORECASE)


def _split_clauses(text: str) -> list[str]:
    """Split document text into clean sentence/clause units for comparison."""
    raw_lines = [re.sub(r"\s+", " ", ln).strip() for ln in re.split(r"[\r\n]+|(?<=[.!?])\s+", text)]
    seen = set()
    clauses = []
    for ln in raw_lines:
        if len(ln) < 18 or ln in seen:
            continue
        seen.add(ln)
        clauses.append(ln)
    return clauses


REFERENCE_TEMPLATES = {
    "msa": [
        ("Payment Terms", "payment invoice net days fee compensation"),
        ("Limitation of Liability", "liability cap damages consequential"),
        ("Indemnification", "indemnify hold harmless third party claims"),
        ("Confidentiality", "confidential non-disclosure proprietary information"),
        ("Termination", "terminate termination notice breach convenience"),
        ("Data Security & Privacy", "security encryption data residency gdpr soc2"),
        ("Governing Law", "governing law jurisdiction dispute arbitration"),
    ],
    "nda": [
        ("Definition of Confidential Information", "confidential information proprietary trade secret"),
        ("Permitted Use & Disclosure", "permitted use purpose disclose employees"),
        ("Term & Survival", "term years survival post-termination"),
        ("Return or Destruction of Data", "return destroy certify destruction"),
        ("Remedies & Injunctive Relief", "injunctive relief breach remedies"),
    ],
    "sla": [
        ("Uptime Guarantee", "uptime availability monthly percentage"),
        ("Service Credits & Penalties", "service credit penalty fee credit"),
        ("Response & Resolution Times", "response time resolution severity p1"),
        ("Scheduled Maintenance", "maintenance window notice downtime"),
        ("Reporting & Monitoring", "monitoring report metrics dashboard"),
    ],
}


def check_template_coverage(text: str, template_id: str) -> list[str]:
    """Detect required clauses missing from a document against a reference template."""
    reqs = REFERENCE_TEMPLATES.get(template_id.lower())
    if not reqs:
        return []
    lower_text = text.lower()
    missing = []
    for clause_name, keywords in reqs:
        kw_list = keywords.split()
        hits = sum(1 for kw in kw_list if kw in lower_text)
        if hits == 0:
            missing.append(clause_name)
    return missing


def compare_document_texts(text_a: str, text_b: str, template_id: str = "none") -> dict:
    """Semantic + lexical comparison: added, removed, modified, paraphrased, metric diffs & template gaps."""
    clauses_a = _split_clauses(text_a)
    clauses_b = _split_clauses(text_b)

    set_a = set(clauses_a)
    set_b = set(clauses_b)

    only_a = [c for c in clauses_a if c not in set_b]
    only_b = [c for c in clauses_b if c not in set_a]

    # Compute semantic embeddings for unmatched clauses in one batch
    sem_matrix = {}
    if only_a and only_b:
        try:
            all_vecs = get_embeddings_batch(only_a + only_b)
            vecs_a = np.array(all_vecs[: len(only_a)], dtype="float32")
            vecs_b = np.array(all_vecs[len(only_a) :], dtype="float32")
            norms_a = np.linalg.norm(vecs_a, axis=1, keepdims=True)
            norms_b = np.linalg.norm(vecs_b, axis=1, keepdims=True)
            norms_a[norms_a == 0] = 1.0
            norms_b[norms_b == 0] = 1.0
            sim_mat = (vecs_a / norms_a) @ (vecs_b / norms_b).T
            for i in range(len(only_a)):
                for j in range(len(only_b)):
                    sem_matrix[(i, j)] = float(sim_mat[i, j])
        except Exception:
            sem_matrix = {}

    modified = []
    paraphrased = []
    matched_b = set()
    removed = []

    for i, ca in enumerate(only_a):
        best_idx = -1
        best_score = 0.0
        best_lex = 0.0
        best_sem = 0.0
        for j, cb in enumerate(only_b):
            if j in matched_b:
                continue
            lex = difflib.SequenceMatcher(None, ca.lower(), cb.lower()).ratio()
            sem = sem_matrix.get((i, j), lex)
            combined = max(lex, sem)
            if combined > best_score:
                best_score = combined
                best_idx = j
                best_lex = lex
                best_sem = sem

        if best_idx != -1 and (best_sem >= 0.62 or best_lex >= 0.48):
            matched_b.add(best_idx)
            cb = only_b[best_idx]
            nums_a = set(re.findall(r"\d+(?:\.\d+)?%?", ca))
            nums_b = set(re.findall(r"\d+(?:\.\d+)?%?", cb))
            # Check if numbers/amounts differ meaningfully (e.g. 30 days vs one month is handled by LLM/semantic)
            if best_sem >= 0.62 and best_lex < 0.75 and (nums_a == nums_b or ("30" in nums_a and "month" in cb.lower()) or ("month" in ca.lower() and "30" in nums_b)):
                paraphrased.append({
                    "doc_a": ca,
                    "doc_b": cb,
                    "semantic_similarity": round(best_sem, 2),
                })
            else:
                modified.append({
                    "before": ca,
                    "after": cb,
                    "similarity": round(best_lex, 2),
                    "semantic_similarity": round(best_sem, 2),
                })
        else:
            removed.append(ca)

    added = [cb for idx, cb in enumerate(only_b) if idx not in matched_b]

    dates_a = set(_DATE_RE.findall(text_a))
    dates_b = set(_DATE_RE.findall(text_b))
    amounts_a = set(_AMOUNT_RE.findall(text_a))
    amounts_b = set(_AMOUNT_RE.findall(text_b))
    obl_a = {c for c in clauses_a if _OBLIGATION_RE.search(c)}
    obl_b = {c for c in clauses_b if _OBLIGATION_RE.search(c)}

    missing_template = check_template_coverage(text_b, template_id) if template_id and template_id != "none" else []

    return {
        "added_clauses": added[:15],
        "removed_clauses": removed[:15],
        "modified_clauses": modified[:15],
        "paraphrased_equivalents": paraphrased[:10],
        "missing_template_clauses": missing_template,
        "metric_changes": {
            "dates": {"removed": sorted(dates_a - dates_b), "added": sorted(dates_b - dates_a)},
            "amounts": {"removed": sorted(amounts_a - amounts_b), "added": sorted(amounts_b - amounts_a)},
            "obligations": {"removed": sorted(obl_a - obl_b)[:10], "added": sorted(obl_b - obl_a)[:10]},
        },
    }


def normalize_section(text):
    import re
    text = re.sub(r"\.+", "", text)   # remove dots
    text = re.sub(r"\s+", " ", text)  # clean spaces
    return text.strip()


def extract_sections(text):
    import re

    lines = text.split("\n")
    sections = []

    for line in lines:
        line = line.strip()

        if len(line) < 5:
            continue

        # remove numbers-heavy lines
        if re.search(r"\d{2,}", line):
            continue

        # remove dotted lines
        if "...." in line:
            continue

        # keep only meaningful uppercase headings
        if line.isupper() and len(line.split()) <= 8:
            sections.append(normalize_section(line))

    return list(set(sections))


# -------- OLLAMA LLM --------
def get_model(task):
    # Use ultra-lightweight gemma3:1b (~815 MB) to keep RAM usage minimal on 8 GB systems
    if task in ("extract", "final", "validate"):
        return "gemma3:1b"

    return "gemma3:1b"


def ask_ollama(prompt, model="gemma3:1b", num_predict=240, json_mode=False, num_ctx=1536, keep_alive=None):
    try:
        ka = keep_alive if keep_alive is not None else (0 if config.low_ram_mode else config.ollama_chat_keep_alive)
        payload = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "keep_alive": ka,
            "options": {
                "num_predict": num_predict,
                "num_ctx": num_ctx,
                "temperature": 0.0,
                "repeat_penalty": 1.1,
            }
        }
        if json_mode:
            payload["format"] = "json"

        response = _session.post(
            f"{OLLAMA_BASE_URL}/api/generate",
            json=payload,
            timeout=300
        )
        response.raise_for_status()

        return response.json()["response"]

    except Exception as e:
        print(f"[ERROR] {model}: {e}")
        return "Error"


def ask_ollama_json(prompt, model="gemma3:1b", num_predict=650) -> dict:
    """Call Ollama in JSON format mode and parse into a dict safely."""
    raw = ask_ollama(prompt, model=model, num_predict=num_predict, json_mode=True, num_ctx=2560)
    if not raw or raw == "Error":
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end > start:
            try:
                parsed = json.loads(raw[start:end + 1])
                return parsed if isinstance(parsed, dict) else {}
            except Exception:
                return {}
        return {}


def safe_ask(prompt, task):
    model = get_model(task)
    num_predict = 300 if task == "extract" else 340
    result = ask_ollama(prompt, model, num_predict=num_predict)

    if "Error" in result and model != "gemma2:2b":
        print("[FALLBACK] Switching to gemma2:2b")
        return ask_ollama(prompt, "gemma2:2b", num_predict=num_predict)

    return result
