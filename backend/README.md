# iZone — Backend

FastAPI + Ollama + FAISS + BM25 local-first RAG engine.

## Quick Start

```bash
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000
```

Interactive API docs: **http://localhost:8000/docs**

## Module Structure

```text
backend/
├── main.py                  # FastAPI routes & startup
├── config.py                # Centralized AppConfig (env-configurable)
├── db.py                    # SQLite schema & safe additive migrations
├── ingestion/               # Multi-format parsers (PDF/DOCX/TXT/MD/CSV/XLSX/PPTX) & background worker
├── chunking.py              # Structure-aware parent-child & table chunking
├── bm25_store.py            # Persistent per-document BM25 lexical index
├── retrieval_engine.py      # QueryProcessor, ScopeResolver, HybridRetriever, Reranker, ContextBuilder
├── grounding.py             # Claim-to-evidence grounding validator
├── conversation_service.py  # Persistent conversations, messages & citations
├── chat_service.py          # Grounded RAG chat & SSE streaming
├── system_monitor.py        # RAM diagnostics & Ollama model lifecycle controls
├── operations.py            # Collections, metadata & multi-document utilities
├── eval_rag.py              # 54-question multi-domain RAG evaluation suite
└── tests/                   # Unit & API integration tests
```

## Key Endpoints

- **Documents**: `POST /documents/upload`, `GET /documents`, `GET /documents/{id}/status`, `GET /documents/{id}/preview`, `POST /documents/{id}/reprocess`, `DELETE /documents/{id}`
- **Collections**: `POST /collections`, `GET /collections`, `GET/PATCH/DELETE /collections/{id}`, `POST/DELETE /collections/{id}/documents`
- **Conversations & Chat**: `POST/GET /conversations`, `GET/PATCH/DELETE /conversations/{id}`, `POST /conversations/{id}/messages` (JSON or SSE `stream=true`), `POST /conversations/{id}/regenerate`
- **Retrieval**: `POST /retrieval/search`, `POST /retrieval/multi-search`
- **System & RAM**: `GET /settings/models`, `GET /system/metrics`, `POST /system/free-memory`, `POST /system/warmup`, `PATCH /system/config`

## Tests & Evaluation

```bash
python -m unittest discover -s tests -v
python eval_rag.py --split all
```
