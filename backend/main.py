from fastapi.middleware.cors import CORSMiddleware
from fastapi import BackgroundTasks, FastAPI, File, Form, UploadFile
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel
import os
import shutil
import time
import sqlite3
import json
import uuid
from datetime import datetime
from chat_service import (
    answer_conversation_turn,
    regenerate_last_turn,
    stream_conversation_turn,
)
from config import config
from conversation_service import (
    create_conversation,
    delete_conversation,
    get_conversation,
    list_conversations,
    list_messages,
    update_conversation,
)
from db import init_database
from ingestion import (
    create_pending_document,
    delete_document_complete,
    get_document_status,
    get_supported_extensions,
    ingestion_worker,
    run_ingestion_sync,
    schedule_reprocess,
    validate_upload_bytes,
)
from reports import generate_report_text, build_pdf_report, build_docx_report, build_deadlines_xlsx
from retrieval_engine import RetrievalConfig, retrieval_engine
from system_monitor import free_system_memory, get_system_metrics, warmup_ollama_model
from workflows import run_document_workflow, build_knowledge_graph, WORKFLOW_CONFIGS
from operations import (
    init_operations_tables,
    update_document_metadata,
    list_collections,
    create_collection,
    delete_collection,
    get_collection,
    update_collection,
    set_collection_document,
    search_documents_by_metadata,
    find_duplicate_documents,
    multi_document_search,
    build_consolidated_report,
)
from utils import (
    extract_text, extract_pages, chunk_text, chunk_pages, create_index, search, ask_ollama, ask_ollama_json,
    extract_sections, chunks_store, reset_index, create_batches,
    get_model, safe_ask, select_chunks, dedupe_chunks, select_high_signal_chunks,
    create_document_index, load_document_index, search_document, search_document_with_evidence, delete_document_files,
    compare_document_texts
)

app = FastAPI()

batch_data = {
    "batches": [],
    "current": 0,
    "results": [],
    "mode": "manual"
}

processing_status = {
    "status": "idle",     # idle / processing / done / error
    "step": "",           # current step description
    "current": 0,
    "total": 0,
    "message": ""
}

logs = []
jobs = {}

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# -------- SQLITE DB --------
DB_PATH = os.getenv("DB_PATH", config.db_path)

def init_db():
    init_database(DB_PATH)

def save_to_db(filename, total_batches, total_chunks, batch_summaries, final_report):
    con = sqlite3.connect(DB_PATH)
    con.execute(
        "INSERT INTO history (filename, timestamp, total_batches, total_chunks, batch_summaries, final_report) VALUES (?,?,?,?,?,?)",
        (filename, datetime.now().isoformat(), total_batches, total_chunks,
         json.dumps(batch_summaries), final_report)
    )
    con.commit()
    con.close()

def save_document(document_id, filename, total_chunks, total_batches=0, embedding_dim=0, batch_summaries=None, final_report=""):
    con = sqlite3.connect(DB_PATH)
    con.execute(
        """
        INSERT OR REPLACE INTO documents
        (document_id, filename, created_at, total_chunks, total_batches, embedding_dim, batch_summaries, final_report)
        VALUES (?,?,?,?,?,?,?,?)
        """,
        (
            document_id,
            filename,
            datetime.now().isoformat(),
            total_chunks,
            total_batches,
            embedding_dim,
            json.dumps(batch_summaries or []),
            final_report or "",
        ),
    )
    con.commit()
    con.close()

init_db()
init_operations_tables(DB_PATH)


def _is_pdf(file: UploadFile) -> bool:
    return bool(file.filename and file.filename.lower().endswith(".pdf"))


# -------- UPLOAD & PROCESS DOCUMENT (BACKWARD-COMPATIBLE + MULTI-FORMAT) --------
@app.post("/upload")
def upload_pdf(file: UploadFile = File(...)):
    content = file.file.read()
    validation = validate_upload_bytes(file.filename or "upload", content, DB_PATH)
    if not validation.valid:
        return JSONResponse({"error": validation.error}, status_code=400)

    document_id, job_id, stored_path = create_pending_document(
        DB_PATH, validation.filename, content, validation
    )
    result = run_ingestion_sync(document_id, job_id, stored_path, DB_PATH)
    if result.get("status") == "Failed":
        return JSONResponse(
            {"error": result.get("error", "Document processing failed."), "document_id": document_id},
            status_code=400,
        )

    # Keep legacy global store updated for backward compatibility
    _, doc_chunks = load_document_index(document_id)
    plain_chunks = [c["text"] for c in (doc_chunks or [])]
    reset_index()
    try:
        if plain_chunks:
            create_index(plain_chunks)
    except Exception:
        pass

    return {
        "document_id": document_id,
        "filename": validation.filename,
        "file_type": result.get("file_type", validation.file_type),
        "file_size": validation.file_size,
        "page_count": result.get("page_count", 0),
        "text_length": result.get("text_length", 0),
        "message": "Document processed successfully",
        "chunks": result.get("chunks", 0),
        "embedding_dim": result.get("embedding_dim", 0),
        "is_duplicate": validation.is_duplicate,
        "duplicate_of": validation.duplicate_of,
    }


@app.post("/documents/upload")
def upload_documents(
    files: list[UploadFile] = File(...),
    collection_id: str | None = Form(None),
    tags: str | None = Form(None),
    category: str | None = Form(None),
    description: str | None = Form(None),
):
    """Multi-file, multi-format upload with validation, duplicate detection, and background ingestion."""
    if not files:
        return JSONResponse({"error": "No files provided."}, status_code=400)

    parsed_tags = [t.strip() for t in (tags or "").split(",") if t.strip()]
    base_meta = {
        "tags": parsed_tags,
        "category": (category or "").strip(),
        "notes": (description or "").strip(),
        "workspace": "Default",
    }

    accepted = []
    rejected = []

    for upload_file in files:
        content = upload_file.file.read()
        validation = validate_upload_bytes(upload_file.filename or "upload", content, DB_PATH)
        if not validation.valid:
            rejected.append({
                "filename": validation.filename,
                "file_type": validation.file_type,
                "file_size": validation.file_size,
                "error": validation.error,
            })
            continue

        document_id, job_id, stored_path = create_pending_document(
            DB_PATH, validation.filename, content, validation, metadata=base_meta
        )
        if collection_id:
            set_collection_document(DB_PATH, collection_id, document_id, attach=True)

        ingestion_worker.enqueue(document_id, job_id, stored_path, DB_PATH)
        accepted.append({
            "document_id": document_id,
            "job_id": job_id,
            "filename": validation.filename,
            "file_type": validation.file_type,
            "file_size": validation.file_size,
            "status": "Uploaded",
            "is_duplicate": validation.is_duplicate,
            "duplicate_of": validation.duplicate_of,
        })

    if not accepted:
        return JSONResponse(
            {
                "error": rejected[0]["error"] if len(rejected) == 1 else "All uploaded files failed validation.",
                "accepted": [],
                "rejected": rejected,
                "supported_formats": list(get_supported_extensions()),
            },
            status_code=400,
        )

    return JSONResponse(
        {
            "accepted": accepted,
            "rejected": rejected,
            "supported_formats": list(get_supported_extensions()),
        },
        status_code=202,
    )


class MetadataUpdateRequest(BaseModel):
    tags: list[str] | None = None
    category: str | None = None
    author: str | None = None
    workspace: str | None = None
    notes: str | None = None


class MultiSearchRequest(BaseModel):
    document_ids: list[str]
    query: str
    top_k: int = 6
    history: list[str] | None = None


class ConsolidatedReportRequest(BaseModel):
    document_ids: list[str]
    report_type: str = "executive"
    export_format: str = "json"


class CollectionCreateRequest(BaseModel):
    name: str
    description: str = ""
    workspace: str = "Default"


class CollectionDocRequest(BaseModel):
    document_id: str


class CollectionUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    workspace: str | None = None


class ConversationCreateRequest(BaseModel):
    title: str = "New Conversation"
    scope_type: str = "single"
    scope_document_ids: list[str] = []
    scope_collection_id: str = ""


class ConversationUpdateRequest(BaseModel):
    title: str | None = None
    scope_type: str | None = None
    scope_document_ids: list[str] | None = None
    scope_collection_id: str | None = None


class ChatMessageRequest(BaseModel):
    content: str
    model: str | None = None
    top_k: int = 6
    stream: bool = False


class RegenerateRequest(BaseModel):
    model: str | None = None
    top_k: int = 6


class SystemConfigPatch(BaseModel):
    low_ram_mode: bool | None = None
    max_cached_doc_indexes: int | None = None


class RetrievalSearchRequest(BaseModel):
    query: str
    document_id: str | None = None
    document_ids: list[str] | None = None
    collection_id: str | None = None
    scope_type: str = "single"
    top_k: int = 6
    history: list[str] | None = None
    hydrate_parents: bool = True


# -------- DOCUMENT REGISTRY (LIST / METADATA / DEDUPE / MULTI-DOC / COLLECTIONS) --------
@app.get("/documents")
def list_documents():
    con = sqlite3.connect(DB_PATH)
    rows = con.execute(
        """
        SELECT document_id, filename, created_at, total_chunks, total_batches, embedding_dim,
               final_report, metadata_json, file_type, file_size, page_count, text_length,
               embedding_model, status, error_message, updated_at
        FROM documents ORDER BY created_at DESC
        """
    ).fetchall()
    links = con.execute("SELECT document_id, collection_id FROM collection_documents").fetchall()
    con.close()
    doc_cols: dict[str, list[str]] = {}
    for did, cid in links:
        doc_cols.setdefault(did, []).append(cid)
    docs_out = []
    for r in rows:
        try:
            meta = json.loads(r[7] or "{}")
            if not isinstance(meta, dict):
                meta = {}
        except Exception:
            meta = {}
        docs_out.append({
            "document_id": r[0],
            "filename": r[1],
            "created_at": r[2],
            "total_chunks": r[3],
            "total_batches": r[4],
            "embedding_dim": r[5],
            "has_report": bool(r[6]),
            "file_type": r[8] or "pdf",
            "file_size": r[9] or 0,
            "page_count": r[10] or 0,
            "text_length": r[11] or 0,
            "embedding_model": r[12] or config.embedding_model,
            "status": r[13] or "Ready",
            "error_message": r[14] or "",
            "updated_at": r[15] or r[2],
            "metadata": {
                "tags": meta.get("tags") or [],
                "category": meta.get("category") or "",
                "author": meta.get("author") or "",
                "workspace": meta.get("workspace") or "Default",
                "notes": meta.get("notes") or "",
            },
            "collection_ids": doc_cols.get(r[0], []),
        })
    return {"documents": docs_out}


@app.get("/documents/search-metadata")
def search_metadata_endpoint(
    q: str = "",
    tag: str = "",
    category: str = "",
    workspace: str = "",
    collection_id: str = "",
):
    results = search_documents_by_metadata(
        DB_PATH, q=q, tag=tag, category=category, workspace=workspace, collection_id=collection_id
    )
    return {"documents": results, "count": len(results)}


@app.get("/documents/duplicates")
def detect_duplicates_endpoint(threshold: float = 0.75):
    bounded = max(0.3, min(1.0, float(threshold)))
    return find_duplicate_documents(DB_PATH, threshold=bounded)


@app.post("/documents/multi-search")
def multi_search_endpoint(req: MultiSearchRequest):
    if not req.document_ids or not req.query.strip():
        return JSONResponse({"error": "Select at least one document and enter a query."}, status_code=400)
    return multi_document_search(
        DB_PATH,
        document_ids=req.document_ids,
        query=req.query.strip(),
        top_k=max(2, min(12, req.top_k)),
        previous_queries=req.history,
    )


@app.post("/retrieval/search")
def retrieval_search_endpoint(req: RetrievalSearchRequest):
    if not req.query.strip():
        return JSONResponse({"error": "Query is required."}, status_code=400)

    doc_ids = req.document_ids or ([req.document_id] if req.document_id else None)
    scope = req.scope_type
    if req.collection_id:
        scope = "collection"
    elif doc_ids and len(doc_ids) > 1:
        scope = "multiple"
    elif doc_ids and len(doc_ids) == 1:
        scope = "single"

    cfg = RetrievalConfig(
        top_k=max(1, min(15, req.top_k)),
        hydrate_parents=req.hydrate_parents,
    )
    res = retrieval_engine.search(
        DB_PATH,
        query=req.query.strip(),
        scope_type=scope,
        document_ids=doc_ids,
        collection_id=req.collection_id,
        history=req.history,
        cfg=cfg,
    )
    return {
        "query": res.query,
        "contextualized_query": res.contextualized_query,
        "sub_queries": res.sub_queries,
        "expanded_terms": res.expanded_terms,
        "document_ids": res.document_ids,
        "sufficient": res.sufficient,
        "context_text": res.context_text,
        "citations": res.citations,
    }


@app.post("/retrieval/multi-search")
def retrieval_multi_search_endpoint(req: MultiSearchRequest):
    if not req.document_ids or not req.query.strip():
        return JSONResponse({"error": "Select at least one document and enter a query."}, status_code=400)
    cfg = RetrievalConfig(top_k=max(1, min(15, req.top_k)))
    res = retrieval_engine.search(
        DB_PATH,
        query=req.query.strip(),
        scope_type="multiple",
        document_ids=req.document_ids,
        history=req.history,
        cfg=cfg,
    )
    return {
        "query": res.query,
        "contextualized_query": res.contextualized_query,
        "sub_queries": res.sub_queries,
        "expanded_terms": res.expanded_terms,
        "document_ids": res.document_ids,
        "sufficient": res.sufficient,
        "context_text": res.context_text,
        "citations": res.citations,
    }


# -------- CONVERSATIONS & CHAT --------
@app.post("/conversations")
def create_conversation_endpoint(req: ConversationCreateRequest):
    return create_conversation(
        DB_PATH,
        title=req.title,
        scope_type=req.scope_type,
        scope_document_ids=req.scope_document_ids,
        scope_collection_id=req.scope_collection_id,
    )


@app.get("/conversations")
def list_conversations_endpoint():
    return {"conversations": list_conversations(DB_PATH)}


@app.get("/conversations/{conversation_id}")
def get_conversation_endpoint(conversation_id: str):
    conv = get_conversation(DB_PATH, conversation_id)
    if not conv:
        return JSONResponse({"error": "Conversation not found."}, status_code=404)
    msgs = list_messages(DB_PATH, conversation_id)
    return {**conv, "messages": msgs}


@app.patch("/conversations/{conversation_id}")
def update_conversation_endpoint(conversation_id: str, req: ConversationUpdateRequest):
    updated = update_conversation(
        DB_PATH,
        conversation_id,
        title=req.title,
        scope_type=req.scope_type,
        scope_document_ids=req.scope_document_ids,
        scope_collection_id=req.scope_collection_id,
    )
    if not updated:
        return JSONResponse({"error": "Conversation not found."}, status_code=404)
    return updated


@app.delete("/conversations/{conversation_id}")
def delete_conversation_endpoint(conversation_id: str):
    if not delete_conversation(DB_PATH, conversation_id):
        return JSONResponse({"error": "Conversation not found."}, status_code=404)
    return {"message": "Conversation deleted", "conversation_id": conversation_id}


@app.get("/conversations/{conversation_id}/messages")
def get_conversation_messages_endpoint(conversation_id: str):
    conv = get_conversation(DB_PATH, conversation_id)
    if not conv:
        return JSONResponse({"error": "Conversation not found."}, status_code=404)
    return {"conversation_id": conversation_id, "messages": list_messages(DB_PATH, conversation_id)}


@app.post("/conversations/{conversation_id}/messages")
def post_conversation_message_endpoint(conversation_id: str, req: ChatMessageRequest):
    if not req.content.strip():
        return JSONResponse({"error": "Message content is required."}, status_code=400)
    conv = get_conversation(DB_PATH, conversation_id)
    if not conv:
        return JSONResponse({"error": "Conversation not found."}, status_code=404)

    if req.stream:
        return StreamingResponse(
            stream_conversation_turn(
                DB_PATH,
                conversation_id=conversation_id,
                user_query=req.content,
                model_name=req.model,
                top_k=req.top_k,
            ),
            media_type="text/event-stream",
        )

    return answer_conversation_turn(
        DB_PATH,
        conversation_id=conversation_id,
        user_query=req.content,
        model_name=req.model,
        top_k=req.top_k,
    )


@app.post("/conversations/{conversation_id}/regenerate")
def regenerate_conversation_endpoint(conversation_id: str, req: RegenerateRequest | None = None):
    conv = get_conversation(DB_PATH, conversation_id)
    if not conv:
        return JSONResponse({"error": "Conversation not found."}, status_code=404)
    try:
        return regenerate_last_turn(
            DB_PATH,
            conversation_id=conversation_id,
            model_name=req.model if req else None,
            top_k=req.top_k if req else 6,
        )
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@app.get("/settings/models")
def list_ollama_models():
    """Inspect locally available Ollama models without loading them into RAM."""
    import requests as _req

    models: list[str] = []
    ollama_online = False
    try:
        r = _req.get(f"{config.ollama_base_url}/api/tags", timeout=3)
        if r.ok:
            ollama_online = True
            models = [
                m.get("name", "")
                for m in r.json().get("models", [])
                if m.get("name")
            ]
    except Exception:
        pass
    return {
        "ollama_online": ollama_online,
        "default_model": config.ollama_model,
        "embedding_model": config.embedding_model,
        "available_models": models,
        "supported_formats": list(get_supported_extensions()),
        "low_ram_mode": config.low_ram_mode,
    }


@app.get("/system/metrics")
def system_metrics_endpoint():
    """Return live process RSS, Windows RAM availability, cache stats, and loaded Ollama models."""
    return get_system_metrics(low_ram_mode=config.low_ram_mode)


@app.post("/system/free-memory")
def system_free_memory_endpoint(unload_models: bool = True):
    """Clear LRU index/embedding caches, run GC, and unload Ollama models from RAM."""
    return free_system_memory(unload_models=unload_models)


@app.post("/system/warmup")
def system_warmup_endpoint(model: str | None = None):
    """Pre-warm the active Ollama chat model to avoid cold-start latency."""
    return warmup_ollama_model(model_name=model)


@app.patch("/system/config")
def system_config_patch_endpoint(req: SystemConfigPatch):
    """Update runtime RAM profile without restarting the server."""
    if req.low_ram_mode is not None:
        object.__setattr__(config, "low_ram_mode", req.low_ram_mode)
    if req.max_cached_doc_indexes is not None:
        object.__setattr__(
            config, "max_cached_doc_indexes", max(1, min(20, req.max_cached_doc_indexes))
        )
    return {
        "low_ram_mode": config.low_ram_mode,
        "max_cached_doc_indexes": config.max_cached_doc_indexes,
    }


@app.post("/documents/consolidated-report")
def consolidated_report_endpoint(req: ConsolidatedReportRequest):
    if not req.document_ids:
        return JSONResponse({"error": "Select at least one document."}, status_code=400)
    fmt = req.export_format.lower().strip()
    rtype = req.report_type.lower().strip()
    try:
        bundle = build_consolidated_report(req.document_ids, rtype, _ensure_structured)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=404)

    title_name = f"Consolidated ({len(bundle['filenames'])} docs)"
    if fmt == "pdf":
        data = build_pdf_report(rtype, title_name, bundle["report_text"])
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="izone-consolidated-{rtype}.pdf"'},
        )
    if fmt == "docx":
        data = build_docx_report(rtype, title_name, bundle["report_text"], bundle["consolidated_structured"])
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="izone-consolidated-{rtype}.docx"'},
        )
    if fmt == "xlsx":
        data = build_deadlines_xlsx(title_name, bundle["consolidated_structured"])
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="izone-consolidated-findings.xlsx"'},
        )
    if fmt == "md":
        md = f"# Consolidated {rtype.title()} Report\n\nSources: {', '.join(bundle['filenames'])}\n\n{bundle['report_text']}\n"
        return Response(
            content=md.encode("utf-8"),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="izone-consolidated-{rtype}.md"'},
        )
    return bundle


@app.patch("/documents/{document_id}/metadata")
def patch_document_metadata(document_id: str, req: MetadataUpdateRequest):
    meta = update_document_metadata(
        DB_PATH,
        document_id,
        tags=req.tags,
        category=req.category,
        author=req.author,
        workspace=req.workspace,
        notes=req.notes,
    )
    if meta is None:
        return JSONResponse({"error": "Document not found."}, status_code=404)
    return {"document_id": document_id, "metadata": meta}


@app.get("/collections")
def get_collections_endpoint():
    return {"collections": list_collections(DB_PATH)}


@app.post("/collections")
def create_collection_endpoint(req: CollectionCreateRequest):
    if not req.name.strip():
        return JSONResponse({"error": "Collection name is required."}, status_code=400)
    return create_collection(DB_PATH, req.name, req.description, req.workspace)


@app.get("/collections/{collection_id}")
def get_collection_endpoint(collection_id: str):
    col = get_collection(DB_PATH, collection_id)
    if not col:
        return JSONResponse({"error": "Collection not found."}, status_code=404)
    return col


@app.patch("/collections/{collection_id}")
def update_collection_endpoint(collection_id: str, req: CollectionUpdateRequest):
    col = update_collection(
        DB_PATH,
        collection_id,
        name=req.name,
        description=req.description,
        workspace=req.workspace,
    )
    if not col:
        return JSONResponse({"error": "Collection not found."}, status_code=404)
    return col


@app.delete("/collections/{collection_id}")
def delete_collection_endpoint(collection_id: str):
    if not delete_collection(DB_PATH, collection_id):
        return JSONResponse({"error": "Collection not found."}, status_code=404)
    return {"message": "Collection deleted", "collection_id": collection_id}


@app.post("/collections/{collection_id}/documents")
def add_collection_doc_endpoint(collection_id: str, req: CollectionDocRequest):
    if not set_collection_document(DB_PATH, collection_id, req.document_id, attach=True):
        return JSONResponse({"error": "Collection or document not found."}, status_code=404)
    return {"collection_id": collection_id, "document_id": req.document_id, "attached": True}


@app.delete("/collections/{collection_id}/documents/{document_id}")
def remove_collection_doc_endpoint(collection_id: str, document_id: str):
    if not set_collection_document(DB_PATH, collection_id, document_id, attach=False):
        return JSONResponse({"error": "Collection or document not found."}, status_code=404)
    return {"collection_id": collection_id, "document_id": document_id, "attached": False}


@app.get("/documents/{document_id}/status")
def get_document_status_endpoint(document_id: str):
    status_info = get_document_status(document_id, DB_PATH)
    if not status_info:
        return JSONResponse({"error": "Document not found."}, status_code=404)
    return status_info


@app.post("/documents/{document_id}/reprocess")
def reprocess_document_endpoint(document_id: str):
    ok, payload = schedule_reprocess(document_id, DB_PATH)
    if not ok:
        status_code = 404 if "not found" in payload.get("error", "").lower() else 400
        return JSONResponse(payload, status_code=status_code)
    return JSONResponse(payload, status_code=202)


@app.get("/documents/{document_id}")
def get_document_detail(document_id: str):
    con = sqlite3.connect(DB_PATH)
    row = con.execute(
        """
        SELECT document_id, filename, created_at, total_chunks, total_batches, embedding_dim,
               batch_summaries, final_report, file_type, file_size, page_count, text_length,
               embedding_model, status, error_message, updated_at, metadata_json
        FROM documents WHERE document_id=?
        """,
        (document_id,),
    ).fetchone()
    con.close()
    if not row:
        return JSONResponse({"error": "Document not found."}, status_code=404)

    _, doc_chunks = load_document_index(document_id)
    try:
        meta = json.loads(row[16] or "{}")
        if not isinstance(meta, dict):
            meta = {}
    except Exception:
        meta = {}

    return {
        "document_id": row[0],
        "filename": row[1],
        "created_at": row[2],
        "total_chunks": row[3],
        "total_batches": row[4],
        "embedding_dim": row[5],
        "batch_summaries": json.loads(row[6] or "[]"),
        "final_report": row[7] or "",
        "file_type": row[8] or "pdf",
        "file_size": row[9] or 0,
        "page_count": row[10] or 0,
        "text_length": row[11] or 0,
        "embedding_model": row[12] or config.embedding_model,
        "status": row[13] or "Ready",
        "error_message": row[14] or "",
        "updated_at": row[15] or row[2],
        "metadata": meta,
        "chunks": doc_chunks or [],
    }


@app.get("/documents/{document_id}/preview")
def get_document_preview(document_id: str, page: int | None = None):
    """Return page/unit text for citation navigation and source preview."""
    con = sqlite3.connect(DB_PATH)
    row = con.execute(
        "SELECT filename, file_type, page_count FROM documents WHERE document_id=?",
        (document_id,),
    ).fetchone()
    con.close()
    if not row:
        return JSONResponse({"error": "Document not found."}, status_code=404)

    _, doc_chunks = load_document_index(document_id)
    chunks = doc_chunks or []
    pages_map: dict[int, dict] = {}
    for ch in chunks:
        pg = int(ch.get("page", 1))
        if page is not None and pg != page:
            continue
        entry = pages_map.setdefault(
            pg,
            {
                "page": pg,
                "unit_label": ch.get("unit_label") or f"Page {pg}",
                "sections": [],
                "text": "",
            },
        )
        sec = ch.get("section", "General")
        if sec and sec not in entry["sections"]:
            entry["sections"].append(sec)
        body = ch.get("parent_text") or ch.get("text", "")
        if body and body not in entry["text"]:
            entry["text"] = f"{entry['text']}\n\n{body}".strip() if entry["text"] else body

    return {
        "document_id": document_id,
        "filename": row[0],
        "file_type": row[1] or "pdf",
        "page_count": row[2] or len(pages_map),
        "pages": [pages_map[k] for k in sorted(pages_map.keys())],
    }


@app.delete("/documents/{document_id}")
def delete_document(document_id: str):
    if not delete_document_complete(document_id, DB_PATH):
        return JSONResponse({"error": "Document not found."}, status_code=404)
    return {"message": "Document deleted", "document_id": document_id}


# -------- AUTOMATED DELIVERABLES (PDF / DOCX / XLSX / JSON) --------
def _ensure_structured(document_id: str) -> tuple[str, str, dict, list[dict]]:
    con = sqlite3.connect(DB_PATH)
    row = con.execute(
        "SELECT filename, final_report, structured_extraction FROM documents WHERE document_id=?",
        (document_id,),
    ).fetchone()
    con.close()
    if not row:
        return "", "", {}, []

    filename, final_report, raw_struct = row[0], row[1] or "", row[2] or ""
    _, doc_chunks = load_document_index(document_id)
    doc_chunks = doc_chunks or []

    structured = {}
    if raw_struct:
        try:
            structured = _normalize_extraction(json.loads(raw_struct))
        except Exception:
            structured = {}

    if not structured:
        res = extract_info(document_id=document_id)
        if isinstance(res, dict) and "structured" in res:
            structured = res["structured"]

    return filename, final_report, structured, doc_chunks


@app.get("/documents/{document_id}/report")
def export_document_report(
    document_id: str,
    report_type: str = "executive",
    format: str = "pdf",
):
    filename, final_report, structured, doc_chunks = _ensure_structured(document_id)
    if not filename:
        return JSONResponse({"error": "Document not found."}, status_code=404)

    base = os.path.splitext(filename)[0]
    rtype = report_type.lower()
    fmt = format.lower()

    body_text = generate_report_text(rtype, filename, doc_chunks, final_report, structured)

    if fmt == "json":
        payload = json.dumps(
            {
                "document_id": document_id,
                "filename": filename,
                "report_type": rtype,
                "report_text": body_text,
                "structured": structured,
            },
            indent=2,
            ensure_ascii=False,
        ).encode("utf-8")
        return Response(
            content=payload,
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{base}-{rtype}.json"'},
        )

    if fmt == "docx":
        docx_bytes = build_docx_report(rtype, filename, body_text, structured)
        return Response(
            content=docx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{base}-{rtype}.docx"'},
        )

    pdf_bytes = build_pdf_report(rtype, filename, body_text)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{base}-{rtype}.pdf"'},
    )


@app.get("/documents/{document_id}/deadlines.xlsx")
def export_deadlines_excel(document_id: str):
    filename, _, structured, _ = _ensure_structured(document_id)
    if not filename:
        return JSONResponse({"error": "Document not found."}, status_code=404)

    base = os.path.splitext(filename)[0]
    xlsx_bytes = build_deadlines_xlsx(filename, structured)
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{base}-deadlines.xlsx"'},
    )


# -------- DOCUMENT INTELLIGENCE WORKFLOWS & KNOWLEDGE GRAPH --------
@app.get("/workflows")
def list_workflows():
    return {
        "workflows": [
            {"id": wid, "title": cfg["title"], "keys": list(cfg["keys"])}
            for wid, cfg in WORKFLOW_CONFIGS.items()
        ]
    }


@app.post("/documents/{document_id}/workflow")
def execute_workflow(document_id: str, workflow_id: str):
    filename = _get_document_filename(document_id)
    if filename == "Uploaded Document":
        con = sqlite3.connect(DB_PATH)
        row = con.execute("SELECT filename FROM documents WHERE document_id=?", (document_id,)).fetchone()
        con.close()
        if not row:
            return JSONResponse({"error": "Document not found."}, status_code=404)
        filename = row[0]

    res = run_document_workflow(document_id, filename, workflow_id)
    if "error" in res:
        return JSONResponse(res, status_code=400 if "Unknown" in res["error"] else 404)
    return res


@app.get("/documents/{document_id}/knowledge-graph")
def get_knowledge_graph(document_id: str, refresh: bool = False):
    con = sqlite3.connect(DB_PATH)
    row = con.execute(
        "SELECT filename, knowledge_graph FROM documents WHERE document_id=?",
        (document_id,),
    ).fetchone()
    con.close()
    if not row:
        return JSONResponse({"error": "Document not found."}, status_code=404)

    filename, cached_kg = row[0], row[1]
    if cached_kg and not refresh:
        try:
            parsed = json.loads(cached_kg)
            if isinstance(parsed, dict) and parsed.get("nodes"):
                return parsed
        except Exception:
            pass

    _, _, structured, _ = _ensure_structured(document_id)
    kg = build_knowledge_graph(document_id, filename, structured)

    con = sqlite3.connect(DB_PATH)
    con.execute(
        "UPDATE documents SET knowledge_graph=? WHERE document_id=?",
        (json.dumps(kg), document_id),
    )
    con.commit()
    con.close()
    return kg


# -------- INDEX RESET --------
@app.post("/reset_index")
def reset_index_endpoint():
    reset_index()
    return {"message": "Index reset; upload a new PDF to re-index."}


# -------- SUMMARIZE --------
@app.get("/summarize")
def summarize(document_id: str | None = None):
    if document_id:
        _, doc_chunks = load_document_index(document_id)
        if not doc_chunks:
            return JSONResponse({"error": "Document index not found."}, status_code=404)
        initial_chunks = [c["text"] for c in doc_chunks[:6]]
        relevant_chunks = search_document(document_id, "important points decisions risks summary", top_k=3)
    else:
        initial_chunks = chunks_store[:6]
        relevant_chunks = search("important points decisions risks summary", top_k=3)

    all_chunks = dedupe_chunks(initial_chunks + relevant_chunks)

    prompt = f"""
    Summarize this document clearly in bullet points:

    {all_chunks}
    """

    result = ask_ollama(prompt)
    return {"document_id": document_id, "summary": result}


EXTRACTION_KEYS = (
    "entities",
    "dates",
    "obligations",
    "risks",
    "decisions",
    "action_items",
    "financials",
)


def _coerce_item(key: str, item) -> dict:
    if isinstance(item, dict):
        return item
    text = str(item).strip()
    if key == "entities":
        return {"name": text, "type": "Entity"}
    if key == "dates":
        return {"date": text, "label": "Date"}
    if key == "obligations":
        return {"party": "", "requirement": text}
    if key == "risks":
        return {"severity": "Medium", "risk": text, "impact": ""}
    if key == "decisions":
        return {"decision": text, "status": "Noted"}
    if key == "action_items":
        return {"task": text, "owner": "", "due_date": ""}
    return {"item": text, "amount": text, "type": "Financial"}


def _normalize_extraction(raw: dict) -> dict:
    out = {}
    for key in EXTRACTION_KEYS:
        val = raw.get(key)
        if isinstance(val, list):
            out[key] = [_coerce_item(key, x) for x in val if x]
        elif isinstance(val, dict):
            if key == "financials":
                out[key] = [{"item": k, "amount": str(v), "type": "Financial"} for k, v in val.items() if v]
            else:
                out[key] = [val]
        elif isinstance(val, str) and val.strip():
            out[key] = [_coerce_item(key, val)]
        else:
            out[key] = []
    return out


# -------- EXTRACT IMPORTANT INFO (STRUCTURED JSON) --------
@app.get("/extract")
def extract_info(document_id: str | None = None, refresh: bool = False):
    source_name = "Current Session Document"

    if document_id:
        con = sqlite3.connect(DB_PATH)
        row = con.execute(
            "SELECT filename, structured_extraction FROM documents WHERE document_id=?",
            (document_id,),
        ).fetchone()
        con.close()
        if not row:
            return JSONResponse({"error": "Document not found."}, status_code=404)
        source_name = row[0]
        if row[1] and not refresh:
            try:
                cached = json.loads(row[1])
                if isinstance(cached, dict):
                    return {
                        "document_id": document_id,
                        "filename": source_name,
                        "cached": True,
                        "structured": _normalize_extraction(cached),
                    }
            except Exception:
                pass

        _, doc_chunks = load_document_index(document_id)
        if not doc_chunks:
            return JSONResponse({"error": "Document index not found."}, status_code=404)

        lead_items = [
            {"page": c.get("page", 1), "chunk_index": c.get("chunk_index", 1), "text": c.get("text", "")}
            for c in doc_chunks[:2]
        ]
        sem_items = search_document_with_evidence(
            document_id,
            "entities dates deadlines obligations requirements risks decisions tasks owners budget payments penalties",
            top_k=3,
        )
        seen_idx = set()
        merged = []
        for item in lead_items + sem_items:
            ci = item["chunk_index"]
            if ci not in seen_idx:
                seen_idx.add(ci)
                merged.append(f"[Page {item['page']} · Chunk {ci}]\n{item['text']}")
        excerpts = "\n\n".join(merged[:2])
    else:
        relevant_chunks = search("dates deadlines risks decisions key info payments", top_k=4)
        excerpts = "\n\n".join(relevant_chunks)

    excerpts = excerpts[:2400]
    prompt = f"""
Extract structured JSON from the text below with these exact 7 keys:
entities (people, companies, locations, organizations),
dates (dates, deadlines, effective dates),
obligations (requirements and responsibilities),
risks (potential risks and warnings),
decisions (decisions and approvals),
action_items (tasks, owners, due dates),
financials (amounts, payments, budgets, penalties).
Only include facts explicitly in the text. Use [] if none.

Text:
{excerpts}
"""
    raw_json = ask_ollama_json(prompt, num_predict=550)
    structured = _normalize_extraction(raw_json)

    if document_id:
        con = sqlite3.connect(DB_PATH)
        con.execute(
            "UPDATE documents SET structured_extraction=? WHERE document_id=?",
            (json.dumps(structured), document_id),
        )
        con.commit()
        con.close()

    return {
        "document_id": document_id,
        "filename": source_name,
        "cached": False,
        "structured": structured,
    }


def _get_document_filename(document_id: str) -> str:
    con = sqlite3.connect(DB_PATH)
    row = con.execute("SELECT filename FROM documents WHERE document_id=?", (document_id,)).fetchone()
    con.close()
    return row[0] if row else "Uploaded Document"


# -------- SEARCH DOCUMENT --------
@app.get("/search")
def search_doc(query: str, document_id: str | None = None, history: str | None = None):
    source_name = "Current Session Document"
    evidence_items = []
    prev_queries = []
    if history:
        try:
            parsed_hist = json.loads(history)
            if isinstance(parsed_hist, list):
                prev_queries = [str(x) for x in parsed_hist if x]
        except Exception:
            prev_queries = [h.strip() for h in history.split("|") if h.strip()]

    if document_id:
        evidence_items = search_document_with_evidence(
            document_id, query, top_k=4, previous_queries=prev_queries
        )
        if not evidence_items:
            return JSONResponse({"error": "Document index not found."}, status_code=404)
        source_name = _get_document_filename(document_id)
        formatted_excerpts = "\n\n".join(
            f"[Page {item['page']} · Chunk {item['chunk_index']} · Section: {item.get('section', 'General')}]\n{item['text']}"
            for item in evidence_items
        )
    else:
        results = search(query, top_k=3)
        formatted_excerpts = "\n\n".join(results)

    top_rerank = evidence_items[0].get("rerank_score", 0.0) if evidence_items else 0.0
    if top_rerank >= 0.45:
        prompt = f"""
        Answer the user's query concisely using ONLY the facts in the document excerpts below.
        List all relevant items, numbers, dates, and terms directly from the excerpts.

        Query: "{query}"

        Document Excerpts:
        {formatted_excerpts}
        """
    else:
        prompt = f"""
        Answer the user's query concisely using ONLY the document excerpts below.
        Strict rules:
        - Extract and list the relevant facts, items, numbers, dates, and terms directly from the excerpts.
        - Only reply "Insufficient information in the provided document." if NONE of the excerpts contain information relevant to the query.
        - Do NOT guess or fabricate facts not present in the excerpts.

        Query: "{query}"

        Document Excerpts:
        {formatted_excerpts}
        """

    answer = ask_ollama(prompt).strip()
    lower_ans = answer.lower()
    top_score = max(
        (evidence_items[0].get("rerank_score", 0.0), evidence_items[0].get("score", 0.0))
    ) if evidence_items else 0.0
    insufficient = (
        "insufficient information" in lower_ans
        or "not found in the provided document" in lower_ans
        or (bool(evidence_items) and evidence_items[0].get("score", 0.0) < 0.25 and evidence_items[0].get("rerank_score", 0.0) < 0.30)
    )

    if insufficient and "insufficient information" not in lower_ans and "not found in the provided document" not in lower_ans:
        answer = "Insufficient information in the provided document to answer this question reliably."

    top_strength = "Insufficient evidence" if insufficient else (evidence_items[0]["strength"] if evidence_items else "Moderate evidence")
    formatted_evidence = (
        []
        if insufficient
        else [
            {
                "source": source_name,
                "page": item["page"],
                "chunk_index": item["chunk_index"],
                "section": item.get("section", "General"),
                "has_table": bool(item.get("has_table", False)),
                "snippet": item["text"][:320].strip() + ("..." if len(item["text"]) > 320 else ""),
                "strength": item["strength"],
                "score": item.get("rerank_score", item["score"]),
            }
            for item in evidence_items
        ]
    )

    return {
        "document_id": document_id,
        "filename": source_name,
        "query": query,
        "results": answer,
        "confidence": top_strength,
        "insufficient_evidence": insufficient,
        "expanded_terms": evidence_items[0].get("expanded_terms", []) if evidence_items else [],
        "evidence": formatted_evidence,
    }


# -------- BATCH PROCESSING --------

@app.get("/batch-status")
def batch_status():
    return {
        "current": batch_data["current"],
        "total": len(batch_data["batches"]),
        "completed": len(batch_data["results"])
    }


@app.get("/health")
def health_check():
    """Standard load-balancer / container healthcheck endpoint."""
    return {"status": "ok"}


@app.get("/status")
def get_status():
    """Real-time processing status — poll this from the frontend."""
    return processing_status


@app.get("/logs")
def get_logs():
    """Return all processing log entries."""
    return {"logs": logs}


@app.get("/evidence")
def get_evidence():
    """Return full structured batch results with source + analysis."""
    return {"batches": batch_data["results"]}


@app.get("/insights")
def get_insights():
    """Flatten structured results for UI consumption."""
    insights = []
    for item in batch_data["results"]:
        if isinstance(item, dict):
            insights.append({
                "batch_id": item.get("batch_id"),
                "analysis": item.get("analysis", ""),
                "source": item.get("source", [])
            })
        else:
            insights.append({"batch_id": None, "analysis": item, "source": []})
    return {"insights": insights}


@app.get("/results")
def get_partial_results():
    """Return current batch results (partial during processing, full when done)."""
    results = []
    for item in batch_data["results"]:
        if isinstance(item, dict):
            results.append({
                "batch_id": item.get("batch_id"),
                "analysis": item.get("analysis", ""),
            })
        else:
            results.append({"batch_id": None, "analysis": str(item)})
    return {
        "results": results,
        "current": processing_status.get("current", len(results)),
        "total": processing_status.get("total", 0),
        "status": processing_status.get("status", "idle")
    }


# -------- HISTORY --------
@app.get("/history")
def get_history():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    rows = con.execute("SELECT id, filename, timestamp, total_batches, total_chunks FROM history ORDER BY id DESC").fetchall()
    con.close()
    return {"history": [dict(r) for r in rows]}


@app.get("/history/{item_id}")
def get_history_item(item_id: int):
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    row = con.execute("SELECT * FROM history WHERE id=?", (item_id,)).fetchone()
    con.close()
    if not row:
        return {"error": "Not found"}
    d = dict(row)
    d["batch_summaries"] = json.loads(d["batch_summaries"])
    return d


@app.delete("/history/{item_id}")
def delete_history_item(item_id: int):
    con = sqlite3.connect(DB_PATH)
    con.execute("DELETE FROM history WHERE id=?", (item_id,))
    con.commit()
    con.close()
    return {"message": f"Item {item_id} deleted"}


@app.post("/start-batch")
async def start_batch(file: UploadFile = File(...), mode: str = "manual"):
    """Upload a PDF and split it into batches, ready for step-by-step processing."""
    global batch_data

    file_path = f"temp_{file.filename}"
    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    text = extract_text(file_path)
    all_chunks = chunk_text(text, chunk_size=800)
    chunks = select_chunks(all_chunks)

    try:
        reset_index()
        create_index(all_chunks)
        important_chunks = search("risk penalty deadline scope", top_k=10)
        chunks = dedupe_chunks(chunks + important_chunks)
    except Exception as e:
        print(f"[WARN] Important chunk selection skipped: {e}")

    batches = create_batches(chunks, batch_size=4)

    batch_data = {
        "batches": batches,
        "current": 0,
        "results": [],
        "mode": mode
    }

    processing_status.update({
        "status": "processing",
        "step": "Initializing batches",
        "current": 0,
        "total": len(batches),
        "message": "Batch processing started"
    })

    return {
        "total_batches": len(batches),
        "total_chunks": len(chunks),
        "mode": mode,
        "message": "Batch processing started"
    }


@app.get("/next-batch")
def process_next_batch():
    global batch_data, processing_status, logs

    if not batch_data["batches"]:
        return {"error": "No batch started"}

    if batch_data["current"] >= len(batch_data["batches"]):
        return {"message": "All batches completed"}

    batch = batch_data["batches"][batch_data["current"]]
    batch_num = batch_data["current"] + 1
    total = len(batch_data["batches"])

    processing_status.update({
        "status": "processing",
        "step": "Processing batch",
        "current": batch_num,
        "total": total,
        "message": f"Processing batch {batch_num}/{total}"
    })
    print(f"[INFO] Batch {batch_num}/{total} started")
    logs.append(f"[next-batch] Batch {batch_num}/{total} started")

    start = time.time()

    model = get_model("extract")
    prompt = f"""
You are a Business Analyst.

Do NOT just extract. ANALYZE.

For each point:
- Explain WHY it matters
- Identify IMPACT

Focus on:

1. RISKS (with impact level: High/Medium/Low)
2. TIMELINES (and whether complete or missing)
3. SCOPE (clear or ambiguous)
4. KEY TERMS (with meaning)
5. RED FLAGS (anything unusual or risky)

Format:

RISKS:
- [High] Blacklisting clause -> may disqualify vendor permanently

TIMELINES:
- Submission deadline: ... -> clearly defined / missing / inconsistent

SCOPE:
- ...

KEY TERMS:
- ...

RED FLAGS:
- ...

Content:
{batch}
"""

    result = safe_ask(prompt, "extract")
    elapsed = round(time.time() - start, 2)

    batch_data["results"].append({
        "batch_id": batch_data["current"],
        "source": batch,
        "analysis": result
    })
    batch_data["current"] += 1

    log_msg = f"[next-batch] Batch {batch_num}/{total} done in {elapsed}s"
    logs.append(log_msg)
    print(f"[INFO] {log_msg}")

    if batch_data["current"] >= total:
        processing_status.update({
            "status": "done",
            "step": "Completed",
            "message": "All processing completed"
        })
    else:
        processing_status.update({
            "status": "idle",
            "step": "",
            "message": f"Batch {batch_num} done"
        })

    return {
        "batch_number": batch_data["current"],
        "total_batches": total,
        "result": result,
        "elapsed_sec": elapsed
    }


def _synthesize_hierarchical(summaries: list[str], job: dict) -> str:
    """Group large batch lists into intermediate summaries so num_ctx=1536 never overflows."""
    if len(summaries) <= 5:
        combined_input = summaries
    else:
        job["step"] = "Reducing"
        job["message"] = "Consolidating intermediate batch groups..."
        combined_input = []
        for idx in range(0, len(summaries), 4):
            if job.get("cancelled"):
                return ""
            group = summaries[idx:idx + 4]
            reduce_prompt = f"""
Consolidate these batch analyses into key risks, timelines, scope, and red flags without losing specific numbers or dates:

{group}
"""
            combined_input.append(safe_ask(reduce_prompt, "final"))

    if job.get("cancelled"):
        return ""

    job["step"] = "Finalizing"
    job["message"] = "Generating audited final report..."
    final_prompt = f"""
You are a senior Business Analyst and strict auditor reviewing document batch analyses.

Deliver a concise, precise, decision-ready report covering:
1. CRITICAL RISKS (High/Medium/Low with impact)
2. TIMELINE ANALYSIS (complete or missing elements)
3. SCOPE ANALYSIS (clear or ambiguous)
4. RED FLAGS & INCONSISTENCIES across batches
5. FINAL VERDICT (Low Risk / Medium Risk / High Risk)

Content:
{combined_input}
"""
    return safe_ask(final_prompt, "final")


def _run_batch_job(job_id: str, document_id: str, filename: str, structured_chunks: list[dict], mode: str):
    global processing_status, logs, batch_data
    job = jobs[job_id]
    pipeline_start = time.time()
    all_chunks = [c["text"] for c in structured_chunks]

    try:
        # Persist dedicated FAISS index with page numbers for this document_id
        embedding_dim = 0
        try:
            _, embedding_dim = create_document_index(document_id, structured_chunks)
        except Exception:
            pass

        selected_chunks = all_chunks
        if mode == "fast" and len(all_chunks) > 10:
            job["step"] = "Indexing"
            job["message"] = "Selecting high-signal sections for Fast Executive Scan..."
            reset_index()
            try:
                create_index(all_chunks)
            except Exception:
                pass
            selected_chunks = select_high_signal_chunks(all_chunks, max_chunks=24)

        batches = create_batches(selected_chunks, batch_size=3)
        job["total_chunks"] = len(selected_chunks)
        job["total_batches"] = len(batches)
        job["total"] = len(batches)

        batch_data = {"batches": batches, "current": 0, "results": []}
        logs.clear()
        batch_results = []

        for i, batch in enumerate(batches):
            if job.get("cancelled"):
                job["status"] = "cancelled"
                job["step"] = "Cancelled"
                job["message"] = f"Cancelled at batch {i}/{len(batches)}"
                processing_status.update({"status": "idle", "step": "Cancelled", "message": job["message"]})
                return

            job["step"] = "Processing batch"
            job["current"] = i + 1
            job["message"] = f"Processing batch {i+1}/{len(batches)}"
            processing_status.update({
                "status": "processing",
                "step": "Processing batch",
                "current": i + 1,
                "total": len(batches),
                "message": job["message"],
            })

            batch_start = time.time()
            prompt = f"""
You are a Business Analyst.

Do NOT just extract. ANALYZE.

For each point:
- Explain WHY it matters
- Identify IMPACT

Focus on:

1. RISKS (with impact level: High/Medium/Low)
2. TIMELINES (and whether complete or missing)
3. SCOPE (clear or ambiguous)
4. KEY TERMS (with meaning)
5. RED FLAGS (anything unusual or risky)

Format:

RISKS:
- [High] Blacklisting clause -> may disqualify vendor permanently

TIMELINES:
- Submission deadline: ... -> clearly defined / missing / inconsistent

SCOPE:
- ...

KEY TERMS:
- ...

RED FLAGS:
- ...

Content:
{batch}
"""
            result = safe_ask(prompt, "extract")
            elapsed = round(time.time() - batch_start, 2)

            structured = {"batch_id": i, "source": batch, "analysis": result}
            batch_results.append(structured)
            batch_data["results"].append(structured)
            batch_data["current"] += 1

            log_msg = f"Batch {i+1}/{len(batches)} completed in {elapsed}s"
            logs.append(log_msg)
            job["logs"].append(log_msg)

        if job.get("cancelled"):
            job["status"] = "cancelled"
            job["step"] = "Cancelled"
            job["message"] = "Cancelled before final synthesis"
            return

        if len(batches) == 1:
            validated = batch_results[0]["analysis"]
            job["logs"].append("Single-batch document — skipped redundant synthesis pass")
        else:
            processing_status.update({
                "status": "processing",
                "step": "Finalizing",
                "message": "Generating audited final report..."
            })
            validated = _synthesize_hierarchical([r["analysis"] for r in batch_results], job)
            if job.get("cancelled"):
                job["status"] = "cancelled"
                job["step"] = "Cancelled"
                job["message"] = "Cancelled during final synthesis"
                return

        total_elapsed = round(time.time() - pipeline_start, 2)
        job["logs"].append(f"Pipeline complete in {total_elapsed}s")

        save_to_db(
            filename=filename,
            total_batches=len(batches),
            total_chunks=len(all_chunks),
            batch_summaries=[r["analysis"] for r in batch_results],
            final_report=validated,
        )
        save_document(
            document_id=document_id,
            filename=filename,
            total_chunks=len(all_chunks),
            total_batches=len(batches),
            embedding_dim=embedding_dim,
            batch_summaries=[r["analysis"] for r in batch_results],
            final_report=validated,
        )

        job["result"] = {
            "document_id": document_id,
            "filename": filename,
            "mode": mode,
            "total_chunks": len(all_chunks),
            "analyzed_chunks": len(selected_chunks),
            "total_batches": len(batches),
            "batch_summaries": [r["analysis"] for r in batch_results],
            "final_report": validated,
        }
        job["status"] = "done"
        job["step"] = "Completed"
        job["message"] = f"Completed in {total_elapsed}s"
        processing_status.update({"status": "done", "step": "Completed", "message": job["message"]})
    except Exception as exc:
        job["status"] = "error"
        job["step"] = "Error"
        job["error"] = str(exc)
        job["message"] = str(exc)
        processing_status.update({"status": "error", "step": "Error", "message": str(exc)})


@app.post("/batch-summarize")
def batch_summarize(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    mode: str = Form("full"),
):
    """
    Async batch pipeline:
    Upload -> Extract -> Chunk -> Queue Background Job -> Return job_id immediately (zero HTTP timeout).
    """
    if not _is_pdf(file):
        return JSONResponse({"error": "Only .pdf files are supported."}, status_code=400)

    normalized_mode = "fast" if mode.lower() == "fast" else "full"
    file_path = f"temp_{os.path.basename(file.filename or 'batch.pdf')}"
    try:
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        pages = extract_pages(file_path)
        text = "\n".join(p["text"] for p in pages)
    finally:
        if os.path.exists(file_path):
            os.remove(file_path)

    if len(text.strip()) < 20:
        return {"error": "Text extraction failed (empty or unreadable PDF)"}

    chunks = chunk_pages(pages)
    estimated_chunks = min(len(chunks), 24) if (normalized_mode == "fast" and len(chunks) > 10) else len(chunks)
    estimated_batches = max(1, (estimated_chunks + 2) // 3)

    document_id = f"doc_{uuid.uuid4().hex[:12]}"
    job_id = uuid.uuid4().hex[:12]
    # Keep job registry bounded in long-running deployments
    if len(jobs) >= 50:
        oldest_done = [jid for jid, j in jobs.items() if j.get("status") != "processing"]
        for jid in oldest_done[: max(1, len(jobs) - 49)]:
            jobs.pop(jid, None)

    jobs[job_id] = {
        "job_id": job_id,
        "document_id": document_id,
        "filename": file.filename or "document.pdf",
        "mode": normalized_mode,
        "status": "processing",
        "step": "Queued",
        "current": 0,
        "total": estimated_batches,
        "total_chunks": len(chunks),
        "total_batches": estimated_batches,
        "message": "Job queued...",
        "logs": [],
        "result": None,
        "error": None,
        "cancelled": False,
    }

    background_tasks.add_task(_run_batch_job, job_id, document_id, file.filename or "document.pdf", chunks, normalized_mode)

    return JSONResponse(
        {
            "job_id": job_id,
            "document_id": document_id,
            "filename": file.filename or "document.pdf",
            "mode": normalized_mode,
            "status": "processing",
            "total_chunks": len(chunks),
            "total_batches": estimated_batches,
        },
        status_code=202,
    )


@app.get("/jobs/{job_id}")
def get_job_status(job_id: str):
    job = jobs.get(job_id)
    if not job:
        return JSONResponse({"error": "Job not found."}, status_code=404)
    return job


@app.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        return JSONResponse({"error": "Job not found."}, status_code=404)
    job["cancelled"] = True
    return {"job_id": job_id, "status": "cancelling"}


@app.get("/process-all")
def process_all_batches():
    global batch_data, processing_status, logs

    if not batch_data["batches"]:
        return {"error": "No batch started"}

    results = []
    pipeline_start = time.time()

    try:
        for i, batch in enumerate(batch_data["batches"]):
            processing_status.update({
                "status": "processing",
                "step": "Processing batch",
                "current": i + 1,
                "total": len(batch_data["batches"]),
                "message": f"Processing batch {i+1}/{len(batch_data['batches'])}"
            })
            print(f"[INFO] Batch {i+1}/{len(batch_data['batches'])} started")
            logs.append(f"Batch {i+1} started")

            batch_start = time.time()
            model = get_model("extract")
            prompt = f"""
You are a Business Analyst.

Do NOT just extract. ANALYZE.

For each point:
- Explain WHY it matters
- Identify IMPACT

Focus on:

1. RISKS (with impact level: High/Medium/Low)
2. TIMELINES (and whether complete or missing)
3. SCOPE (clear or ambiguous)
4. KEY TERMS (with meaning)
5. RED FLAGS (anything unusual or risky)

Format:

RISKS:
- [High] Blacklisting clause -> may disqualify vendor permanently

TIMELINES:
- Submission deadline: ... -> clearly defined / missing / inconsistent

SCOPE:
- ...

KEY TERMS:
- ...

RED FLAGS:
- ...

Content:
{batch}
            """
            result = safe_ask(prompt, "extract")
            elapsed = round(time.time() - batch_start, 2)
            structured = {"batch_id": i, "source": batch, "analysis": result}
            results.append(structured)
            logs.append(f"Batch {i+1} done in {elapsed}s")
            print(f"[INFO] Batch {i+1} done in {elapsed}s")

        total_elapsed = round(time.time() - pipeline_start, 2)
        batch_data["results"] = results
        batch_data["current"] = len(batch_data["batches"])

        processing_status.update({
            "status": "done",
            "step": "Completed",
            "message": "All processing completed"
        })
        print(f"[INFO] process-all done in {total_elapsed}s")

        return {
            "message": "All batches processed",
            "total_batches": len(results),
            "elapsed_sec": total_elapsed
        }

    except Exception as e:
        processing_status.update({
            "status": "error",
            "step": "Error",
            "message": str(e)
        })
        print(f"[ERROR] process-all failed: {e}")
        return {"error": str(e)}


@app.get("/final-summary")
def final_summary():
    global batch_data

    if not batch_data["results"]:
        return {"error": "No results to combine"}

    combined = [r["analysis"] for r in batch_data["results"]]

    prompt = f"""
You are a senior Business Analyst reviewing multiple document sections.

Your job is NOT to summarize.

Your job is to:

1. Identify CRITICAL RISKS
2. Detect INCONSISTENCIES across batches
3. Highlight MISSING INFORMATION
4. Combine into DECISION-READY insights

Output:

CRITICAL RISKS:
- [High] ...
- [Medium] ...

TIMELINE ANALYSIS:
- Complete / Incomplete
- Missing elements

SCOPE ANALYSIS:
- Clearly defined / ambiguous

KEY OBSERVATIONS:
- ...

RED FLAGS:
- ...

INCONSISTENCIES:
- Batch X says..., Batch Y missing...

FINAL VERDICT:
- Low Risk / Medium Risk / High Risk Tender

Content:
{combined}
"""

    final = safe_ask(prompt, "final")

    validation_prompt = f"""
Act as a strict auditor.

Check:
- Are risks clearly identified?
- Are timelines fully captured?
- Any weak or generic statements?
- Any missing critical insight?

Rewrite the report to make it:
- precise
- critical
- decision-ready

Content:
{final}
"""
    validated = safe_ask(validation_prompt, "validate")

    return {"final_summary": validated}


# -------- COMPARE --------
@app.post("/compare")
async def compare_docs(files: list[UploadFile], template: str = Form("none")):
    docs_sections = []
    docs_texts = []
    docs_names = []

    for file in files:
        if not _is_pdf(file):
            return JSONResponse({"error": f"Only .pdf files are supported ({file.filename})."}, status_code=400)

        name = os.path.basename(file.filename or "compare.pdf")
        file_path = f"temp_{name}"
        try:
            with open(file_path, "wb") as buffer:
                shutil.copyfileobj(file.file, buffer)

            text = extract_text(file_path)
            sections = extract_sections(text)
            docs_sections.append(sections)
            docs_texts.append(text)
            docs_names.append(name)
        finally:
            if os.path.exists(file_path):
                os.remove(file_path)

    if not docs_sections:
        return {"common_sections": [], "anomalies": []}

    from collections import Counter

    all_sections = [sec for doc in docs_sections for sec in doc]
    counts = Counter(all_sections)
    min_count = len(docs_sections) if len(docs_sections) <= 2 else len(docs_sections) - 1
    common = [sec for sec, count in counts.items() if count >= min_count]

    common_set = set(common)
    anomalies = []
    for i, sec in enumerate(docs_sections):
        diff = set(sec) - common_set
        if diff:
            anomalies.append({
                "doc_index": i,
                "unique_sections": list(diff)
            })

    diff_data = {
        "added_clauses": [],
        "removed_clauses": [],
        "modified_clauses": [],
        "paraphrased_equivalents": [],
        "missing_template_clauses": [],
        "metric_changes": {"dates": {"removed": [], "added": []}, "amounts": {"removed": [], "added": []}, "obligations": {"removed": [], "added": []}},
    }
    contradictions = []
    comparison_summary = "Documents are semantically equivalent."

    if len(docs_texts) >= 2:
        diff_data = compare_document_texts(docs_texts[0], docs_texts[1], template_id=template)
        has_changes = bool(
            diff_data["added_clauses"]
            or diff_data["removed_clauses"]
            or diff_data["modified_clauses"]
        )
        if has_changes:
            diff_brief = {
                "modified": [
                    {"index": idx, "before": m["before"], "after": m["after"]}
                    for idx, m in enumerate(diff_data["modified_clauses"][:6])
                ],
                "added": diff_data["added_clauses"][:5],
                "removed": diff_data["removed_clauses"][:5],
                "dates": diff_data["metric_changes"]["dates"],
                "amounts": diff_data["metric_changes"]["amounts"],
            }
            cmp_prompt = f"""
Compare Document A ({docs_names[0]}) and Document B ({docs_names[1]}) using the changes below.
Return ONLY valid JSON with:
- "contradictions": [{{"topic": "...", "doc_a": "...", "doc_b": "...", "severity": "High|Medium|Low"}}]
- "impact_analysis": [{{"index": 0, "meaning_change": "Legal|Operational|Financial|Wording", "impact": "1-sentence impact"}}]
- "comparison_summary": concise 2-3 sentence executive summary of legal/operational meaning changes.

Changes:
{json.dumps(diff_brief, ensure_ascii=False)[:2200]}
"""
            llm_cmp = ask_ollama_json(cmp_prompt, num_predict=520)
            raw_c = llm_cmp.get("contradictions")
            if isinstance(raw_c, list):
                contradictions = [c for c in raw_c if isinstance(c, dict)]

            impacts = llm_cmp.get("impact_analysis")
            if isinstance(impacts, list):
                for imp in impacts:
                    if isinstance(imp, dict) and isinstance(imp.get("index"), int):
                        i_mod = imp["index"]
                        if 0 <= i_mod < len(diff_data["modified_clauses"]):
                            diff_data["modified_clauses"][i_mod]["meaning_change"] = str(imp.get("meaning_change") or "Operational")
                            diff_data["modified_clauses"][i_mod]["impact"] = str(imp.get("impact") or "")

            if isinstance(llm_cmp.get("comparison_summary"), str) and llm_cmp["comparison_summary"].strip():
                comparison_summary = llm_cmp["comparison_summary"].strip()
            else:
                comparison_summary = (
                    f"Detected {len(diff_data['modified_clauses'])} modified, "
                    f"{len(diff_data['added_clauses'])} added, and "
                    f"{len(diff_data['removed_clauses'])} removed clauses between {docs_names[0]} and {docs_names[1]}."
                )

    return {
        "doc_a": docs_names[0] if len(docs_names) > 0 else "",
        "doc_b": docs_names[1] if len(docs_names) > 1 else "",
        "common_sections": list(common),
        "anomalies": anomalies,
        "added_clauses": diff_data["added_clauses"],
        "removed_clauses": diff_data["removed_clauses"],
        "modified_clauses": diff_data["modified_clauses"],
        "paraphrased_equivalents": diff_data["paraphrased_equivalents"],
        "missing_template_clauses": diff_data["missing_template_clauses"],
        "metric_changes": diff_data["metric_changes"],
        "contradictions": contradictions,
        "comparison_summary": comparison_summary,
    }
