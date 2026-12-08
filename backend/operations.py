import hashlib
import json
import math
import re
import sqlite3
import uuid
from collections import Counter
from datetime import datetime
from typing import Callable

from utils import ask_ollama, load_document_index, search_document_with_evidence

STRUCTURED_KEYS = (
    "entities",
    "dates",
    "obligations",
    "risks",
    "decisions",
    "action_items",
    "financials",
)


def init_operations_tables(db_path: str) -> None:
    """Initialize metadata column, collections, and workspace tables."""
    con = sqlite3.connect(db_path)
    try:
        con.execute("ALTER TABLE documents ADD COLUMN metadata_json TEXT DEFAULT '{}'")
    except sqlite3.OperationalError:
        pass
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS collections (
            collection_id TEXT PRIMARY KEY,
            name          TEXT NOT NULL,
            description   TEXT DEFAULT '',
            workspace     TEXT DEFAULT 'Default',
            created_at    TEXT NOT NULL
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS collection_documents (
            collection_id TEXT NOT NULL,
            document_id   TEXT NOT NULL,
            added_at      TEXT NOT NULL,
            PRIMARY KEY (collection_id, document_id)
        )
        """
    )
    con.commit()
    con.close()


def _parse_meta(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def update_document_metadata(
    db_path: str,
    document_id: str,
    tags: list[str] | None = None,
    category: str | None = None,
    author: str | None = None,
    workspace: str | None = None,
    notes: str | None = None,
) -> dict | None:
    """Update user-editable metadata fields on an indexed document."""
    con = sqlite3.connect(db_path)
    row = con.execute(
        "SELECT metadata_json FROM documents WHERE document_id=?",
        (document_id,),
    ).fetchone()
    if not row:
        con.close()
        return None

    meta = _parse_meta(row[0])
    if tags is not None:
        meta["tags"] = [t.strip() for t in tags if str(t).strip()]
    if category is not None:
        meta["category"] = category.strip()
    if author is not None:
        meta["author"] = author.strip()
    if workspace is not None:
        meta["workspace"] = workspace.strip() or "Default"
    if notes is not None:
        meta["notes"] = notes.strip()
    meta["updated_at"] = datetime.now().isoformat()

    con.execute(
        "UPDATE documents SET metadata_json=? WHERE document_id=?",
        (json.dumps(meta), document_id),
    )
    con.commit()
    con.close()
    return meta


def list_collections(db_path: str) -> list[dict]:
    """Return all collections/workspaces along with their member document IDs."""
    con = sqlite3.connect(db_path)
    cols = con.execute(
        "SELECT collection_id, name, description, workspace, created_at FROM collections ORDER BY created_at DESC"
    ).fetchall()
    links = con.execute(
        "SELECT collection_id, document_id FROM collection_documents"
    ).fetchall()
    con.close()

    members: dict[str, list[str]] = {}
    for cid, did in links:
        members.setdefault(cid, []).append(did)

    return [
        {
            "collection_id": r[0],
            "name": r[1],
            "description": r[2] or "",
            "workspace": r[3] or "Default",
            "created_at": r[4],
            "document_ids": members.get(r[0], []),
            "document_count": len(members.get(r[0], [])),
        }
        for r in cols
    ]


def create_collection(db_path: str, name: str, description: str = "", workspace: str = "Default") -> dict:
    cid = f"col_{uuid.uuid4().hex[:10]}"
    now = datetime.now().isoformat()
    con = sqlite3.connect(db_path)
    con.execute(
        "INSERT INTO collections (collection_id, name, description, workspace, created_at) VALUES (?,?,?,?,?)",
        (cid, name.strip(), description.strip(), workspace.strip() or "Default", now),
    )
    con.commit()
    con.close()
    return {
        "collection_id": cid,
        "name": name.strip(),
        "description": description.strip(),
        "workspace": workspace.strip() or "Default",
        "created_at": now,
        "document_ids": [],
        "document_count": 0,
    }


def get_collection(db_path: str, collection_id: str) -> dict | None:
    con = sqlite3.connect(db_path)
    row = con.execute(
        "SELECT collection_id, name, description, workspace, created_at FROM collections WHERE collection_id=?",
        (collection_id,),
    ).fetchone()
    if not row:
        con.close()
        return None
    links = con.execute(
        "SELECT document_id FROM collection_documents WHERE collection_id=?",
        (collection_id,),
    ).fetchall()
    con.close()
    doc_ids = [r[0] for r in links]
    return {
        "collection_id": row[0],
        "name": row[1],
        "description": row[2] or "",
        "workspace": row[3] or "Default",
        "created_at": row[4],
        "document_ids": doc_ids,
        "document_count": len(doc_ids),
    }


def update_collection(
    db_path: str,
    collection_id: str,
    name: str | None = None,
    description: str | None = None,
    workspace: str | None = None,
) -> dict | None:
    existing = get_collection(db_path, collection_id)
    if not existing:
        return None
    new_name = name.strip() if (name is not None and name.strip()) else existing["name"]
    new_desc = description.strip() if description is not None else existing["description"]
    new_ws = (workspace.strip() or "Default") if workspace is not None else existing["workspace"]
    con = sqlite3.connect(db_path)
    con.execute(
        "UPDATE collections SET name=?, description=?, workspace=? WHERE collection_id=?",
        (new_name, new_desc, new_ws, collection_id),
    )
    con.commit()
    con.close()
    return {**existing, "name": new_name, "description": new_desc, "workspace": new_ws}


def delete_collection(db_path: str, collection_id: str) -> bool:
    con = sqlite3.connect(db_path)
    con.execute("DELETE FROM collection_documents WHERE collection_id=?", (collection_id,))
    cur = con.execute("DELETE FROM collections WHERE collection_id=?", (collection_id,))
    con.commit()
    con.close()
    return cur.rowcount > 0


def set_collection_document(db_path: str, collection_id: str, document_id: str, attach: bool = True) -> bool:
    con = sqlite3.connect(db_path)
    col_ok = con.execute("SELECT 1 FROM collections WHERE collection_id=?", (collection_id,)).fetchone()
    doc_ok = con.execute("SELECT 1 FROM documents WHERE document_id=?", (document_id,)).fetchone()
    if not col_ok or not doc_ok:
        con.close()
        return False
    if attach:
        con.execute(
            "INSERT OR IGNORE INTO collection_documents (collection_id, document_id, added_at) VALUES (?,?,?)",
            (collection_id, document_id, datetime.now().isoformat()),
        )
    else:
        con.execute(
            "DELETE FROM collection_documents WHERE collection_id=? AND document_id=?",
            (collection_id, document_id),
        )
    con.commit()
    con.close()
    return True


def search_documents_by_metadata(
    db_path: str,
    q: str = "",
    tag: str = "",
    category: str = "",
    workspace: str = "",
    collection_id: str = "",
) -> list[dict]:
    """Filter indexed documents across filename, user metadata, workspace, collections, and extracted fields."""
    con = sqlite3.connect(db_path)
    rows = con.execute(
        "SELECT document_id, filename, created_at, total_chunks, final_report, structured_extraction, metadata_json "
        "FROM documents ORDER BY created_at DESC"
    ).fetchall()
    links = con.execute("SELECT document_id, collection_id FROM collection_documents").fetchall()
    con.close()

    doc_cols: dict[str, list[str]] = {}
    for did, cid in links:
        doc_cols.setdefault(did, []).append(cid)

    q_low = q.strip().lower()
    tag_low = tag.strip().lower()
    cat_low = category.strip().lower()
    ws_low = workspace.strip().lower()

    results = []
    for r in rows:
        did, fname, created_at, total_chunks, final_report, ext_raw, meta_raw = r
        meta = _parse_meta(meta_raw)
        cols = doc_cols.get(did, [])

        if collection_id and collection_id not in cols:
            continue
        doc_ws = str(meta.get("workspace") or "Default")
        if ws_low and doc_ws.lower() != ws_low:
            continue
        doc_cat = str(meta.get("category") or "")
        if cat_low and cat_low not in doc_cat.lower():
            continue
        doc_tags = [str(t) for t in (meta.get("tags") or [])]
        if tag_low and not any(tag_low in t.lower() for t in doc_tags):
            continue

        if q_low:
            haystack = " ".join([
                fname,
                doc_cat,
                str(meta.get("author") or ""),
                doc_ws,
                str(meta.get("notes") or ""),
                " ".join(doc_tags),
                ext_raw or "",
            ]).lower()
            if q_low not in haystack:
                continue

        results.append({
            "document_id": did,
            "filename": fname,
            "created_at": created_at,
            "total_chunks": total_chunks,
            "has_report": bool(final_report),
            "metadata": {
                "tags": doc_tags,
                "category": doc_cat,
                "author": str(meta.get("author") or ""),
                "workspace": doc_ws,
                "notes": str(meta.get("notes") or ""),
            },
            "collection_ids": cols,
        })

    return results


def _text_shingles(text: str, k: int = 3) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    if len(words) >= k:
        return {" ".join(words[i : i + k]) for i in range(len(words) - k + 1)}
    compact = re.sub(r"\s+", " ", text.lower()).strip()
    if len(compact) < 6:
        return {compact} if compact else set()
    return {compact[i : i + 6] for i in range(len(compact) - 5)}


def _token_cosine(a: Counter, b: Counter) -> float:
    if not a or not b:
        return 0.0
    common = set(a.keys()) & set(b.keys())
    dot = sum(a[t] * b[t] for t in common)
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def find_duplicate_documents(db_path: str, threshold: float = 0.75) -> dict:
    """Detect exact and near-duplicate documents across the registry using hashing + shingle/token similarity."""
    con = sqlite3.connect(db_path)
    rows = con.execute(
        "SELECT document_id, filename, total_chunks, created_at FROM documents ORDER BY created_at DESC"
    ).fetchall()
    con.close()

    sigs = []
    for did, fname, total_chunks, created_at in rows:
        _, chunks = load_document_index(did)
        full_text = "\n".join(c.get("text", "") for c in (chunks or []))
        norm_text = re.sub(r"\s+", " ", full_text.lower()).strip()
        if not norm_text:
            continue
        sigs.append({
            "document_id": did,
            "filename": fname,
            "total_chunks": total_chunks,
            "created_at": created_at,
            "sha256": hashlib.sha256(norm_text.encode("utf-8")).hexdigest(),
            "shingles": _text_shingles(norm_text),
            "tokens": Counter(re.findall(r"[a-z0-9]+", norm_text)),
        })

    pairs = []
    for i in range(len(sigs)):
        for j in range(i + 1, len(sigs)):
            a, b = sigs[i], sigs[j]
            if a["sha256"] == b["sha256"]:
                sim = 1.0
                match_type = "exact_duplicate"
            else:
                sa, sb = a["shingles"], b["shingles"]
                union = len(sa | sb)
                jacc = (len(sa & sb) / union) if union else 0.0
                cos = _token_cosine(a["tokens"], b["tokens"])
                sim = round(0.4 * jacc + 0.6 * cos, 3)
                if sim < threshold:
                    continue
                match_type = "near_duplicate"

            pairs.append({
                "doc_a": {"document_id": a["document_id"], "filename": a["filename"], "total_chunks": a["total_chunks"]},
                "doc_b": {"document_id": b["document_id"], "filename": b["filename"], "total_chunks": b["total_chunks"]},
                "similarity": sim,
                "match_type": match_type,
            })

    pairs.sort(key=lambda p: p["similarity"], reverse=True)
    return {
        "threshold": threshold,
        "total_documents": len(rows),
        "duplicate_pairs": pairs,
    }


def multi_document_search(
    db_path: str,
    document_ids: list[str],
    query: str,
    top_k: int = 6,
    previous_queries: list[str] | None = None,
) -> dict:
    """Query multiple selected documents while keeping each document's FAISS/BM25 index separate."""
    con = sqlite3.connect(db_path)
    placeholders = ",".join("?" for _ in document_ids)
    rows = con.execute(
        f"SELECT document_id, filename FROM documents WHERE document_id IN ({placeholders})",
        tuple(document_ids),
    ).fetchall()
    con.close()
    name_map = {r[0]: r[1] for r in rows}

    merged_hits = []
    per_doc_counts: dict[str, int] = {}
    per_doc_k = max(2, min(4, top_k))

    for did in document_ids:
        if did not in name_map:
            continue
        hits = search_document_with_evidence(
            did, query, top_k=per_doc_k, previous_queries=previous_queries
        )
        per_doc_counts[did] = len(hits)
        for h in hits:
            merged_hits.append({
                **h,
                "document_id": did,
                "source": name_map[did],
            })

    merged_hits.sort(key=lambda x: x.get("rerank_score", x.get("score", 0.0)), reverse=True)
    top_hits = merged_hits[:top_k]

    if not top_hits:
        return {
            "document_ids": document_ids,
            "query": query,
            "results": "Insufficient information in the selected documents.",
            "confidence": "Insufficient evidence",
            "insufficient_evidence": True,
            "evidence": [],
            "per_document_hits": per_doc_counts,
        }

    excerpts = "\n\n".join(
        f"[Document: {h['source']} · Page {h['page']} · Section: {h.get('section', 'General')}]\n{h['text']}"
        for h in top_hits
    )
    prompt = f"""
Answer the user's query concisely using ONLY the excerpts from the selected documents below.
Strict rules:
- Cite which document filename and page each key fact comes from.
- Compare or synthesize across documents when multiple documents contribute relevant facts.
- If the excerpts do NOT contain sufficient information to answer, reply ONLY with: "Insufficient information in the selected documents."

Query: "{query}"

Selected Document Excerpts:
{excerpts}
"""
    answer = ask_ollama(prompt, num_predict=320).strip()
    lower_ans = answer.lower()
    best_score = max(top_hits[0].get("rerank_score", 0.0), top_hits[0].get("score", 0.0))
    insufficient = (
        "insufficient information" in lower_ans
        or "not found in the" in lower_ans
        or (top_hits[0].get("score", 0.0) < 0.25 and top_hits[0].get("rerank_score", 0.0) < 0.30)
    )
    if insufficient and "insufficient information" not in lower_ans:
        answer = "Insufficient information in the selected documents to answer this question reliably."

    evidence = (
        []
        if insufficient
        else [
            {
                "document_id": h["document_id"],
                "source": h["source"],
                "page": h["page"],
                "chunk_index": h["chunk_index"],
                "section": h.get("section", "General"),
                "has_table": bool(h.get("has_table", False)),
                "snippet": h["text"][:320].strip() + ("..." if len(h["text"]) > 320 else ""),
                "strength": h["strength"],
                "score": round(best_score if idx == 0 else h.get("rerank_score", h["score"]), 3),
            }
            for idx, h in enumerate(top_hits)
        ]
    )

    return {
        "document_ids": document_ids,
        "query": query,
        "results": answer,
        "confidence": "Insufficient evidence" if insufficient else top_hits[0]["strength"],
        "insufficient_evidence": insufficient,
        "evidence": evidence,
        "per_document_hits": per_doc_counts,
    }


def build_consolidated_report(
    document_ids: list[str],
    report_type: str,
    ensure_structured_fn: Callable[[str], tuple[str, str, dict, list[dict]]],
) -> dict:
    """Aggregate structured findings and synthesize a consolidated report across selected documents."""
    consolidated: dict[str, list] = {k: [] for k in STRUCTURED_KEYS}
    doc_summaries = []
    filenames = []

    for did in document_ids:
        fname, final_report, structured, chunks = ensure_structured_fn(did)
        filenames.append(fname)
        excerpt = final_report.strip() if final_report and final_report.strip() else (
            chunks[0].get("text", "")[:400] if chunks else ""
        )
        doc_summaries.append({
            "document_id": did,
            "filename": fname,
            "summary": excerpt[:600],
            "counts": {k: len(structured.get(k) or []) for k in STRUCTURED_KEYS},
        })
        for k in STRUCTURED_KEYS:
            for item in structured.get(k) or []:
                if isinstance(item, dict):
                    consolidated[k].append({**item, "source_document": fname, "document_id": did})
                else:
                    consolidated[k].append({"value": str(item), "source_document": fname, "document_id": did})

    digest = "\n".join(
        f"- {d['filename']}: {d['summary'][:260]} (Risks: {d['counts']['risks']}, Dates: {d['counts']['dates']}, Obligations: {d['counts']['obligations']})"
        for d in doc_summaries
    )[:2000]

    focus = {
        "risk": "cross-document risk exposure, conflicting liabilities, and mitigation priorities",
        "compliance": "shared regulatory obligations, deadlines, and compliance gaps",
    }.get(report_type, "executive overview, key dates/financials, cross-document risks, and action items")

    prompt = f"""
Create a concise Consolidated Multi-Document {report_type.title()} Report covering {len(filenames)} documents ({', '.join(filenames)}).
Focus on: {focus}.
Use clear headings and bullet points, referencing specific document filenames.

Document Digest:
{digest}
"""
    report_text = ask_ollama(prompt, num_predict=420).strip()
    if not report_text or report_text == "Error":
        report_text = f"# Consolidated {report_type.title()} Report\n\n" + "\n".join(
            f"## {d['filename']}\n{d['summary'] or 'Structured findings extracted.'}" for d in doc_summaries
        )

    return {
        "document_ids": document_ids,
        "filenames": filenames,
        "report_type": report_type,
        "generated_at": datetime.now().isoformat(),
        "report_text": report_text,
        "consolidated_structured": consolidated,
        "document_summaries": doc_summaries,
    }
