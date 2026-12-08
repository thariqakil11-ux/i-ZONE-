# iZone — Local-First RAG Document Chatbot

> **General-purpose, local-first AI document assistant.**  
> Upload PDF, Word, Markdown, Text, CSV, Excel, or PowerPoint files, organize them into knowledge collections, and chat with grounded answers and clickable page/section citations — powered locally by Ollama, FastAPI, FAISS, BM25, SQLite, and React 19.

---

## Key Features

- **Multi-Format Ingestion**: Supports `.pdf` (PyMuPDF + RapidOCR fallback for scanned pages), `.docx`, `.txt`, `.md`/`.markdown`, `.csv`, `.xlsx`, and `.pptx`.
- **Lifecycle & Background Queue**: Tracks `Uploaded → Extracting → Chunking → Embedding → Indexing → Ready / Failed` via a serialized worker tailored for CPU / 8 GB RAM machines.
- **Unified Hybrid Retrieval**: Structure-aware parent-child chunking (preserving table headers and row values), per-document FAISS + persistent BM25 indexes, cross-document RRF, CPU-friendly rule-based reranking, and parent context hydration.
- **Persistent Conversations & Grounding**: SQLite-backed conversations with single-document, multi-document, or collection retrieval scopes, follow-up contextualization, claim-to-evidence grounding checks, SSE streaming, regeneration, and explicit insufficient-evidence refusals.
- **Modern Workspace UI**: 4-tab React + TypeScript + Tailwind CSS v4 interface (`Chat`, `Documents`, `Collections`, `Settings`) with a clickable citation source preview drawer.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Frontend | React 19, TypeScript, Vite 6, Tailwind CSS v4 |
| Backend | Python 3.10+, FastAPI, Uvicorn, SQLite |
| Embeddings & LLM | Ollama (`nomic-embed-text`, `gemma3:1b` / `phi3`) |
| Retrieval | FAISS (`faiss-cpu`) + persistent JSON BM25 + RRF |
| Document Parsing | PyMuPDF, RapidOCR, python-docx, openpyxl, python-pptx |

---

## Project Structure

```text
izone/
├── backend/
│   ├── main.py                  # FastAPI routes & app entrypoint
│   ├── config.py                # Centralized AppConfig
│   ├── db.py                    # SQLite schema & safe additive migrations
│   ├── ingestion/               # Pluggable parsers, normalizer, background worker
│   ├── chunking.py              # Structure-aware parent-child & table chunking
│   ├── bm25_store.py            # Persistent per-document BM25 index
│   ├── retrieval_engine.py      # QueryProcessor, ScopeResolver, HybridRetriever, Reranker, ContextBuilder
│   ├── grounding.py             # Claim-to-evidence grounding validator
│   ├── conversation_service.py  # Persistent conversation, message, and citation CRUD
│   ├── chat_service.py          # Grounded RAG chat orchestration & SSE streaming
│   ├── eval_rag.py              # 54-question multi-domain RAG evaluation suite
│   ├── tests/                   # Unit & API integration tests
│   └── requirements.txt
└── frontend/
    └── src/
        ├── App.tsx              # 4-tab workspace (Chat, Documents, Collections, Settings)
        ├── api.ts               # Typed REST & SSE client
        ├── types.ts             # Shared TypeScript interfaces
        └── components/
            ├── ChatView.tsx
            ├── DocumentsView.tsx
            ├── CollectionsView.tsx
            └── SettingsView.tsx
```

---

## Running Locally

### 1. Prerequisites
- Python 3.10+
- Node.js 18+
- [Ollama](https://ollama.com/) running locally with models pulled:
  ```bash
  ollama pull nomic-embed-text
  ollama pull gemma3:1b
  ```

### 2. Backend
```bash
cd backend
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000
```

### 3. Frontend
```bash
cd frontend
npm install
npm run dev
```

---

## Testing & Evaluation

Run all backend unit and API integration tests:
```bash
python -m unittest discover -s backend/tests -v
```

Run the 54-question multi-domain RAG evaluation suite:
```bash
python backend/eval_rag.py --split all
```

Run frontend type-checking and production build:
```bash
cd frontend
npm run lint
npm run build
```
