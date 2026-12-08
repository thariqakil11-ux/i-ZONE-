"""Persistent conversation, message, citation, and retrieval-scope management."""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from db import db_session


def _parse_doc_ids(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(x) for x in parsed if x]
    except Exception:
        pass
    return []


def create_conversation(
    db_path: str,
    title: str = "New Conversation",
    scope_type: str = "single",
    scope_document_ids: list[str] | None = None,
    scope_collection_id: str | None = None,
) -> dict[str, Any]:
    cid = f"conv_{uuid.uuid4().hex[:12]}"
    now = datetime.now().isoformat()
    doc_ids = list(dict.fromkeys(d for d in (scope_document_ids or []) if d))
    col_id = (scope_collection_id or "").strip()

    normalized_scope = scope_type if scope_type in ("single", "multiple", "collection") else "single"
    if col_id:
        normalized_scope = "collection"
    elif len(doc_ids) > 1:
        normalized_scope = "multiple"

    clean_title = (title or "New Conversation").strip() or "New Conversation"
    with db_session(db_path) as con:
        con.execute(
            """
            INSERT INTO conversations (
                conversation_id, title, scope_type, scope_collection_id,
                scope_document_ids, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?)
            """,
            (cid, clean_title, normalized_scope, col_id, json.dumps(doc_ids), now, now),
        )

    return {
        "conversation_id": cid,
        "title": clean_title,
        "scope_type": normalized_scope,
        "scope_collection_id": col_id,
        "scope_document_ids": doc_ids,
        "created_at": now,
        "updated_at": now,
        "message_count": 0,
    }


def list_conversations(db_path: str) -> list[dict[str, Any]]:
    with db_session(db_path) as con:
        rows = con.execute(
            """
            SELECT c.conversation_id, c.title, c.scope_type, c.scope_collection_id,
                   c.scope_document_ids, c.created_at, c.updated_at,
                   COUNT(m.message_id) AS msg_count
            FROM conversations c
            LEFT JOIN messages m ON m.conversation_id = c.conversation_id
            GROUP BY c.conversation_id
            ORDER BY c.updated_at DESC
            """
        ).fetchall()

    return [
        {
            "conversation_id": r[0],
            "title": r[1],
            "scope_type": r[2],
            "scope_collection_id": r[3] or "",
            "scope_document_ids": _parse_doc_ids(r[4]),
            "created_at": r[5],
            "updated_at": r[6],
            "message_count": r[7],
        }
        for r in rows
    ]


def get_conversation(db_path: str, conversation_id: str) -> dict[str, Any] | None:
    with db_session(db_path) as con:
        row = con.execute(
            """
            SELECT conversation_id, title, scope_type, scope_collection_id,
                   scope_document_ids, created_at, updated_at
            FROM conversations WHERE conversation_id=?
            """,
            (conversation_id,),
        ).fetchone()
    if not row:
        return None
    return {
        "conversation_id": row[0],
        "title": row[1],
        "scope_type": row[2],
        "scope_collection_id": row[3] or "",
        "scope_document_ids": _parse_doc_ids(row[4]),
        "created_at": row[5],
        "updated_at": row[6],
    }


def update_conversation(
    db_path: str,
    conversation_id: str,
    title: str | None = None,
    scope_type: str | None = None,
    scope_document_ids: list[str] | None = None,
    scope_collection_id: str | None = None,
) -> dict[str, Any] | None:
    existing = get_conversation(db_path, conversation_id)
    if not existing:
        return None

    new_title = title.strip() if (title is not None and title.strip()) else existing["title"]
    new_doc_ids = (
        list(dict.fromkeys(d for d in scope_document_ids if d))
        if scope_document_ids is not None
        else existing["scope_document_ids"]
    )
    new_col_id = (
        scope_collection_id.strip()
        if scope_collection_id is not None
        else existing["scope_collection_id"]
    )
    new_scope = scope_type if scope_type in ("single", "multiple", "collection") else existing["scope_type"]
    if scope_collection_id is not None and new_col_id:
        new_scope = "collection"
    elif scope_document_ids is not None and not new_col_id:
        new_scope = "multiple" if len(new_doc_ids) > 1 else "single"

    now = datetime.now().isoformat()
    with db_session(db_path) as con:
        con.execute(
            """
            UPDATE conversations
            SET title=?, scope_type=?, scope_collection_id=?, scope_document_ids=?, updated_at=?
            WHERE conversation_id=?
            """,
            (new_title, new_scope, new_col_id, json.dumps(new_doc_ids), now, conversation_id),
        )

    return {
        **existing,
        "title": new_title,
        "scope_type": new_scope,
        "scope_collection_id": new_col_id,
        "scope_document_ids": new_doc_ids,
        "updated_at": now,
    }


def delete_conversation(db_path: str, conversation_id: str) -> bool:
    with db_session(db_path) as con:
        cur = con.execute("DELETE FROM conversations WHERE conversation_id=?", (conversation_id,))
    return cur.rowcount > 0


def list_messages(db_path: str, conversation_id: str) -> list[dict[str, Any]]:
    with db_session(db_path) as con:
        msg_rows = con.execute(
            """
            SELECT message_id, conversation_id, role, content, insufficient_evidence,
                   confidence, model_name, latency_ms, created_at
            FROM messages
            WHERE conversation_id=?
            ORDER BY created_at ASC, rowid ASC
            """,
            (conversation_id,),
        ).fetchall()

        if not msg_rows:
            return []

        msg_ids = [r[0] for r in msg_rows]
        placeholders = ",".join("?" for _ in msg_ids)
        cit_rows = con.execute(
            f"""
            SELECT citation_id, message_id, document_id, filename, page, unit_label,
                   section, chunk_id, snippet, score
            FROM message_citations
            WHERE message_id IN ({placeholders})
            ORDER BY score DESC
            """,
            tuple(msg_ids),
        ).fetchall()

    cits_by_msg: dict[str, list[dict[str, Any]]] = {}
    for cr in cit_rows:
        cits_by_msg.setdefault(cr[1], []).append({
            "citation_id": cr[0],
            "document_id": cr[2],
            "filename": cr[3],
            "page": cr[4],
            "unit_label": cr[5] or f"Page {cr[4]}",
            "section": cr[6] or "General",
            "chunk_id": cr[7],
            "snippet": cr[8],
            "score": cr[9],
        })

    return [
        {
            "message_id": r[0],
            "conversation_id": r[1],
            "role": r[2],
            "content": r[3],
            "insufficient_evidence": bool(r[4]),
            "confidence": r[5] or "",
            "model_name": r[6] or "",
            "latency_ms": r[7] or 0,
            "created_at": r[8],
            "citations": cits_by_msg.get(r[0], []),
        }
        for r in msg_rows
    ]


def save_message(
    db_path: str,
    conversation_id: str,
    role: str,
    content: str,
    citations: list[dict[str, Any]] | None = None,
    insufficient_evidence: bool = False,
    confidence: str = "",
    model_name: str = "",
    latency_ms: int = 0,
) -> dict[str, Any]:
    mid = f"msg_{uuid.uuid4().hex[:12]}"
    now = datetime.now().isoformat()
    saved_cits: list[dict[str, Any]] = []

    with db_session(db_path) as con:
        con.execute(
            """
            INSERT INTO messages (
                message_id, conversation_id, role, content, insufficient_evidence,
                confidence, model_name, latency_ms, created_at
            ) VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                mid,
                conversation_id,
                role,
                content,
                1 if insufficient_evidence else 0,
                confidence,
                model_name,
                latency_ms,
                now,
            ),
        )
        for cit in citations or []:
            cit_id = f"cit_{uuid.uuid4().hex[:10]}"
            con.execute(
                """
                INSERT INTO message_citations (
                    citation_id, message_id, document_id, filename, page,
                    unit_label, section, chunk_id, snippet, score
                ) VALUES (?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    cit_id,
                    mid,
                    cit.get("document_id", ""),
                    cit.get("filename", ""),
                    int(cit.get("page", 1)),
                    cit.get("unit_label", ""),
                    cit.get("section", "General"),
                    cit.get("chunk_id", ""),
                    cit.get("snippet", ""),
                    float(cit.get("score", 0.0)),
                ),
            )
            saved_cits.append({
                "citation_id": cit_id,
                "document_id": cit.get("document_id", ""),
                "filename": cit.get("filename", ""),
                "page": int(cit.get("page", 1)),
                "unit_label": cit.get("unit_label", f"Page {cit.get('page', 1)}"),
                "section": cit.get("section", "General"),
                "chunk_id": cit.get("chunk_id", ""),
                "snippet": cit.get("snippet", ""),
                "score": float(cit.get("score", 0.0)),
            })

        con.execute(
            "UPDATE conversations SET updated_at=? WHERE conversation_id=?",
            (now, conversation_id),
        )

    return {
        "message_id": mid,
        "conversation_id": conversation_id,
        "role": role,
        "content": content,
        "insufficient_evidence": insufficient_evidence,
        "confidence": confidence,
        "model_name": model_name,
        "latency_ms": latency_ms,
        "created_at": now,
        "citations": saved_cits,
    }


def delete_last_assistant_message(db_path: str, conversation_id: str) -> str | None:
    """Remove the most recent assistant message (for /regenerate) and return the last user prompt."""
    with db_session(db_path) as con:
        last_msg = con.execute(
            """
            SELECT message_id, role FROM messages
            WHERE conversation_id=?
            ORDER BY created_at DESC, rowid DESC LIMIT 1
            """,
            (conversation_id,),
        ).fetchone()
        if last_msg and last_msg[1] == "assistant":
            con.execute("DELETE FROM messages WHERE message_id=?", (last_msg[0],))

        last_user = con.execute(
            """
            SELECT content FROM messages
            WHERE conversation_id=? AND role='user'
            ORDER BY created_at DESC, rowid DESC LIMIT 1
            """,
            (conversation_id,),
        ).fetchone()
    return last_user[0] if last_user else None
