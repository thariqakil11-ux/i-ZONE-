# DocLens – Backend

FastAPI + Ollama powered document analysis engine.

## Quick Start

```bash
# Create and activate virtual environment
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # macOS / Linux

# Install dependencies
pip install -r requirements.txt

# Set up environment
cp .env.example .env
# Edit .env as needed

# Pull the LLM model (first time only)
ollama pull phi3

# Start the server
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

API docs available at: **http://localhost:8000/docs**

## Folder Structure

```
backend/
├── .env              # Local secrets (NOT committed)
├── .env.example      # Template — copy this to .env
├── main.py           # All FastAPI route handlers
├── utils.py          # PDF extraction, FAISS, Ollama helpers
├── requirements.txt  # Python dependencies
├── test_model.py     # Model smoke test
└── analysis_history.db  # Auto-created SQLite database (NOT committed)
```

## Key Endpoints

| Method | Route | Description |
|---|---|---|
| `POST` | `/batch-summarize` | Full pipeline — upload PDF → batch LLM → final report |
| `POST` | `/upload` | Upload PDF and index with FAISS |
| `GET` | `/summarize` | Quick bullet-point document summary |
| `GET` | `/extract` | Extract dates, deadlines, risks |
| `GET` | `/search?query=` | Semantic search |
| `POST` | `/compare` | Compare two PDFs |
| `GET` | `/history` | List saved analyses |
| `GET` | `/status` | Real-time processing status |

See root `README.md` or `/docs` for the full API reference.
