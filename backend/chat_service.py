"""Conversational RAG orchestration service with grounding validation and streaming."""
from __future__ import annotations

import json
import time
from typing import Any, Iterator

import requests

from config import config
from conversation_service import (
    delete_last_assistant_message,
    get_conversation,
    list_messages,
    save_message,
    update_conversation,
)
from grounding import validate_grounding
from retrieval_engine import RetrievalConfig, retrieval_engine
from utils import ask_ollama

INSUFFICIENT_MESSAGE = "I couldn't find sufficient supporting information in the selected documents."
_chat_session = requests.Session()


def _compute_num_ctx(prompt_text: str) -> int:
    # ~4 chars per token + 600 tokens headroom for answer; bounded for 8 GB RAM
    est_tokens = max(1024, len(prompt_text) // 4 + 600)
    max_cap = 2048 if config.low_ram_mode else 3584
    return min(max_cap, max(2048, est_tokens))


def _build_rag_prompt(
    query: str,
    context_text: str,
    recent_turns: list[dict[str, Any]],
    strict_retry: bool = False,
) -> str:
    history_block = ""
    if recent_turns:
        lines = []
        for m in recent_turns[-4:]:
            role_lbl = "User" if m["role"] == "user" else "Assistant"
            lines.append(f"{role_lbl}: {m['content'][:220]}")
        history_block = "Recent Conversation (for pronoun/topic resolution only; evidence overrides history):\n" + "\n".join(lines) + "\n\n"

    strict_line = (
        "- CRITICAL: Copy exact numbers, dates, currency amounts, and proper nouns verbatim from the excerpts.\n"
        if strict_retry
        else ""
    )

    return (
        "You are iZone, a strictly grounded document assistant.\n"
        "Answer the user's question directly using ONLY facts explicitly stated in the Retrieved Evidence below.\n"
        "Strict Grounding Rules:\n"
        "- Cite the source filename and page/unit for every key fact.\n"
        "- Use concise bullet points or Markdown tables when listing items or comparisons.\n"
        "- Distinguish clearly between stated facts and any synthesis.\n"
        "- NEVER guess, extrapolate, or use outside knowledge for missing numbers, dates, names, or claims.\n"
        f"{strict_line}"
        f'- If the excerpts do not contain enough information to answer, reply ONLY with: "{INSUFFICIENT_MESSAGE}"\n\n'
        f"{history_block}"
        f'User Question: "{query}"\n\n'
        f"Retrieved Evidence:\n{context_text}\n"
    )


def _stream_ollama(prompt: str, model: str, num_predict: int = 420) -> Iterator[str]:
    ka = 0 if config.low_ram_mode else config.ollama_chat_keep_alive
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": True,
        "keep_alive": ka,
        "options": {
            "num_predict": num_predict,
            "num_ctx": _compute_num_ctx(prompt),
            "temperature": 0.0,
            "repeat_penalty": 1.1,
        },
    }
    with _chat_session.post(
        f"{config.ollama_base_url}/api/generate",
        json=payload,
        stream=True,
        timeout=300,
    ) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines(decode_unicode=True):
            if not line:
                continue
            try:
                chunk = json.loads(line)
                token = chunk.get("response", "")
                if token:
                    yield token
                if chunk.get("done"):
                    break
            except Exception:
                continue


def _auto_title_if_needed(db_path: str, conv: dict[str, Any], user_query: str) -> None:
    if conv.get("title", "").strip().lower() in ("new conversation", "untitled", ""):
        short = " ".join(user_query.strip().split()[:8])
        if len(user_query.strip().split()) > 8:
            short += "..."
        if short:
            update_conversation(db_path, conv["conversation_id"], title=short)


def answer_conversation_turn(
    db_path: str,
    conversation_id: str,
    user_query: str,
    model_name: str | None = None,
    top_k: int = 6,
    save_user: bool = True,
) -> dict[str, Any]:
    """Run RAG retrieval, generate grounded answer, validate claims, and persist messages."""
    conv = get_conversation(db_path, conversation_id)
    if not conv:
        raise KeyError(f"Conversation '{conversation_id}' not found.")

    clean_query = user_query.strip()
    existing_msgs = list_messages(db_path, conversation_id)
    prev_user_queries = [m["content"] for m in existing_msgs if m["role"] == "user"][-3:]

    user_msg = None
    if save_user:
        user_msg = save_message(db_path, conversation_id, role="user", content=clean_query)
        _auto_title_if_needed(db_path, conv, clean_query)

    start_ms = time.perf_counter()
    active_model = model_name or config.ollama_model
    eff_top_k = min(4, top_k) if config.low_ram_mode else max(1, min(12, top_k))
    eff_ctx_chars = 2800 if config.low_ram_mode else 4200
    cfg = RetrievalConfig(top_k=eff_top_k, max_context_chars=eff_ctx_chars)

    ret = retrieval_engine.search(
        db_path,
        query=clean_query,
        scope_type=conv["scope_type"],
        document_ids=conv["scope_document_ids"],
        collection_id=conv["scope_collection_id"] or None,
        history=prev_user_queries,
        cfg=cfg,
    )

    if not ret.sufficient or not ret.citations:
        latency_ms = int((time.perf_counter() - start_ms) * 1000)
        assistant_msg = save_message(
            db_path,
            conversation_id,
            role="assistant",
            content=INSUFFICIENT_MESSAGE,
            citations=[],
            insufficient_evidence=True,
            confidence="Insufficient evidence",
            model_name=active_model,
            latency_ms=latency_ms,
        )
        return {
            "user_message": user_msg,
            "assistant_message": assistant_msg,
            "retrieval": {
                "document_ids": ret.document_ids,
                "sub_queries": ret.sub_queries,
                "expanded_terms": ret.expanded_terms,
                "sufficient": False,
            },
        }

    prompt = _build_rag_prompt(clean_query, ret.context_text, existing_msgs)
    answer = ask_ollama(prompt, model=active_model, num_predict=420, num_ctx=_compute_num_ctx(prompt)).strip()
    if not answer or answer == "Error":
        answer = INSUFFICIENT_MESSAGE

    lower_ans = answer.lower()
    insufficient = (
        "couldn't find sufficient supporting information" in lower_ans
        or "insufficient information" in lower_ans
    )

    if not insufficient:
        grounding = validate_grounding(answer, ret.context_text)
        if not grounding.grounded:
            retry_prompt = _build_rag_prompt(
                clean_query, ret.context_text, existing_msgs, strict_retry=True
            )
            retry_ans = ask_ollama(
                retry_prompt, model=active_model, num_predict=420, num_ctx=_compute_num_ctx(retry_prompt)
            ).strip()
            if retry_ans and retry_ans != "Error":
                answer = retry_ans
                grounding = validate_grounding(answer, ret.context_text)
            if not grounding.grounded and grounding.all_unsupported:
                unverified = ", ".join(grounding.all_unsupported[:4])
                answer += f"\n\n> **Grounding note:** Please verify the following detail(s) against the cited sources: {unverified}."

    latency_ms = int((time.perf_counter() - start_ms) * 1000)
    top_strength = ret.citations[0].get("strength", "Moderate evidence") if not insufficient else "Insufficient evidence"
    saved_cits = [] if insufficient else ret.citations

    assistant_msg = save_message(
        db_path,
        conversation_id,
        role="assistant",
        content=answer,
        citations=saved_cits,
        insufficient_evidence=insufficient,
        confidence=top_strength,
        model_name=active_model,
        latency_ms=latency_ms,
    )

    return {
        "user_message": user_msg,
        "assistant_message": assistant_msg,
        "retrieval": {
            "document_ids": ret.document_ids,
            "sub_queries": ret.sub_queries,
            "expanded_terms": ret.expanded_terms,
            "sufficient": not insufficient,
        },
    }


def stream_conversation_turn(
    db_path: str,
    conversation_id: str,
    user_query: str,
    model_name: str | None = None,
    top_k: int = 6,
) -> Iterator[str]:
    """SSE generator yielding token deltas and final persisted message metadata."""
    conv = get_conversation(db_path, conversation_id)
    if not conv:
        yield f"data: {json.dumps({'type': 'error', 'error': 'Conversation not found'})}\n\n"
        return

    clean_query = user_query.strip()
    existing_msgs = list_messages(db_path, conversation_id)
    prev_user_queries = [m["content"] for m in existing_msgs if m["role"] == "user"][-3:]
    user_msg = save_message(db_path, conversation_id, role="user", content=clean_query)
    _auto_title_if_needed(db_path, conv, clean_query)

    start_ms = time.perf_counter()
    active_model = model_name or config.ollama_model
    eff_top_k = min(4, top_k) if config.low_ram_mode else max(1, min(12, top_k))
    eff_ctx_chars = 2800 if config.low_ram_mode else 4200
    ret = retrieval_engine.search(
        db_path,
        query=clean_query,
        scope_type=conv["scope_type"],
        document_ids=conv["scope_document_ids"],
        collection_id=conv["scope_collection_id"] or None,
        history=prev_user_queries,
        cfg=RetrievalConfig(top_k=eff_top_k, max_context_chars=eff_ctx_chars),
    )

    if not ret.sufficient or not ret.citations:
        latency_ms = int((time.perf_counter() - start_ms) * 1000)
        assistant_msg = save_message(
            db_path,
            conversation_id,
            role="assistant",
            content=INSUFFICIENT_MESSAGE,
            citations=[],
            insufficient_evidence=True,
            confidence="Insufficient evidence",
            model_name=active_model,
            latency_ms=latency_ms,
        )
        yield f"data: {json.dumps({'type': 'delta', 'text': INSUFFICIENT_MESSAGE})}\n\n"
        yield f"data: {json.dumps({'type': 'done', 'user_message': user_msg, 'assistant_message': assistant_msg})}\n\n"
        return

    prompt = _build_rag_prompt(clean_query, ret.context_text, existing_msgs)
    collected: list[str] = []
    try:
        for token in _stream_ollama(prompt, model=active_model):
            collected.append(token)
            yield f"data: {json.dumps({'type': 'delta', 'text': token})}\n\n"
    except Exception as exc:
        if not collected:
            fallback = ask_ollama(prompt, model=active_model, num_predict=420, num_ctx=2560).strip()
            if fallback and fallback != "Error":
                collected.append(fallback)
                yield f"data: {json.dumps({'type': 'delta', 'text': fallback})}\n\n"
            else:
                yield f"data: {json.dumps({'type': 'error', 'error': str(exc)})}\n\n"
                return

    answer = "".join(collected).strip() or INSUFFICIENT_MESSAGE
    lower_ans = answer.lower()
    insufficient = (
        "couldn't find sufficient supporting information" in lower_ans
        or "insufficient information" in lower_ans
    )
    if not insufficient:
        grounding = validate_grounding(answer, ret.context_text)
        if not grounding.grounded and grounding.all_unsupported:
            note = f"\n\n> **Grounding note:** Please verify the following detail(s) against the cited sources: {', '.join(grounding.all_unsupported[:4])}."
            answer += note
            yield f"data: {json.dumps({'type': 'delta', 'text': note})}\n\n"

    latency_ms = int((time.perf_counter() - start_ms) * 1000)
    top_strength = ret.citations[0].get("strength", "Moderate evidence") if not insufficient else "Insufficient evidence"
    assistant_msg = save_message(
        db_path,
        conversation_id,
        role="assistant",
        content=answer,
        citations=[] if insufficient else ret.citations,
        insufficient_evidence=insufficient,
        confidence=top_strength,
        model_name=active_model,
        latency_ms=latency_ms,
    )
    yield f"data: {json.dumps({'type': 'done', 'user_message': user_msg, 'assistant_message': assistant_msg})}\n\n"


def regenerate_last_turn(
    db_path: str,
    conversation_id: str,
    model_name: str | None = None,
    top_k: int = 6,
) -> dict[str, Any]:
    """Delete the last assistant message and regenerate an answer for the last user query."""
    last_user_query = delete_last_assistant_message(db_path, conversation_id)
    if not last_user_query:
        raise ValueError("No user message found in this conversation to regenerate.")
    return answer_conversation_turn(
        db_path,
        conversation_id=conversation_id,
        user_query=last_user_query,
        model_name=model_name,
        top_k=top_k,
        save_user=False,
    )
