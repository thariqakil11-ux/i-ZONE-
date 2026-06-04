# 🔍 DocLens — izone

> **Local AI-powered document intelligence platform.**  
> Upload PDFs, run batch analysis, compare documents, and review saved history — all powered by a local Ollama LLM, FastAPI backend, and a React/TypeScript frontend.

---

## 📋 Table of Contents

- [Overview](#overview)
- [Features](#features)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Prerequisites](#prerequisites)
- [Getting Started](#getting-started)
  - [1. Clone the repo](#1-clone-the-repo)
  - [2. Backend setup](#2-backend-setup)
  - [3. Frontend setup](#3-frontend-setup)
- [Environment Variables](#environment-variables)
- [API Reference](#api-reference)
- [Contributing](#contributing)
- [License](#license)

---

## Overview

**DocLens** is a fully local document analysis engine. It uses [Ollama](https://ollama.com/) to run LLMs on your machine — no API keys, no cloud, no data leaving your device.

Upload a PDF tender, contract, or any structured document and the system will:

1. Extract and chunk the raw text
2. Build a FAISS vector index for semantic search
3. Run batch-by-batch LLM analysis (risks, timelines, scope, red flags)
4. Generate a final validated, decision-ready report
5. Persist every analysis to a local SQLite database

---

## Features

| Feature | Description |
|---|---|
| 📄 **Batch Analysis** | Full PDF pipeline — upload → chunk → LLM → final report in one click |
| 🔎 **Semantic Search** | FAISS vector index for context-aware chunk retrieval |
| ⚖️ **Document Compare** | Upload two PDFs and identify common sections vs. anomalies |
| 🗂️ **History** | All analyses saved to SQLite; browse, expand, or delete past reports |
| 🌓 **Dark / Light Mode** | System-preference-aware theme with toggle; persisted to `localStorage` |
| 🏠 **100% Local** | Ollama LLM, FastAPI server, SQLite DB — nothing leaves your machine |

---

## Tech Stack

### Backend
| Layer | Technology |
|---|---|
| Framework | [FastAPI](https://fastapi.tiangolo.com/) |
| LLM Runtime | [Ollama](https://ollama.com/) (default model: `phi3`) |
| PDF Extraction | [PyMuPDF](https://pymupdf.readthedocs.io/) |
| Vector Search | [FAISS](https://faiss.ai/) + [sentence-transformers](https://www.sbert.net/) |
| Database | SQLite (via Python `sqlite3`) |
| Server | [Uvicorn](https://www.uvicorn.org/) |

### Frontend
| Layer | Technology |
|---|---|
| Framework | [React 19](https://react.dev/) + [TypeScript](https://www.typescriptlang.org/) |
| Build Tool | [Vite 6](https://vitejs.dev/) |
| Styling | Tailwind CSS v4 |
| HTTP | Native `fetch` API |

---

## Project Structure

```
izone/
│
├── .env.example              # Environment variable template (safe to commit)
├── .gitignore                # Ignores secrets, node_modules, __pycache__, etc.
├── .gitattributes            # Normalises line endings → LF across platforms
├── README.md                 # This file
│
├── backend/                  # Python / FastAPI service
│   ├── .env                  # Local secrets (NOT committed)
│   ├── main.py               # All API endpoints
│   ├── utils.py              # PDF extraction, chunking, FAISS, Ollama helpers
│   ├── requirements.txt      # Python dependencies
│   ├── test_model.py         # Quick model smoke-test
│   └── analysis_history.db   # SQLite database (auto-created, NOT committed)
│
└── frontend/                 # React / TypeScript app
    ├── .env                  # Local env vars (VITE_ prefix, NOT committed)
    ├── index.html            # HTML entry point
    ├── vite.config.ts        # Vite configuration
    ├── tsconfig.json         # TypeScript configuration
    ├── package.json          # Node dependencies & scripts
    ├── public/               # Static assets
    └── src/
        ├── main.tsx          # React entry point
        ├── index.css         # Base styles
        ├── doclens.css       # Component design system
        └── DocLensApp.tsx    # Root app component (Batch, Compare, History tabs)
```

---

## Prerequisites

Make sure the following are installed before you start:

| Requirement | Version | Install |
|---|---|---|
| Python | ≥ 3.10 | [python.org](https://www.python.org/downloads/) |
| Node.js | ≥ 18 | [nodejs.org](https://nodejs.org/) |
| Ollama | latest | [ollama.com](https://ollama.com/) |
| Git | any | [git-scm.com](https://git-scm.com/) |

> **Pull the LLM model before starting:**
> ```bash
> ollama pull phi3
> ```

---

## Getting Started

### 1. Clone the repo

```bash
git clone <your-repo-url>
cd izone
```

---

### 2. Backend setup

```bash
# Navigate to the backend folder
cd backend

# Create and activate a virtual environment
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Copy the environment template
cp ../.env.example .env
# Edit .env and set OLLAMA_MODEL, ports, etc. as needed

# Start the API server
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

The backend will be available at: **http://localhost:8000**  
Interactive API docs (Swagger UI): **http://localhost:8000/docs**

---

### 3. Frontend setup

Open a **new terminal** (keep the backend running):

```bash
# Navigate to the frontend folder
cd frontend

# Install Node dependencies
npm install

# Copy the environment template
cp ../.env.example .env
# Edit VITE_API_BASE_URL if your backend runs on a different port

# Start the development server
npm run dev
```

The frontend will be available at: **http://localhost:5173**

---

## Environment Variables

Copy `.env.example` to `.env` (in both `backend/` and `frontend/`) and fill in your values.

| Variable | Location | Default | Description |
|---|---|---|---|
| `BACKEND_HOST` | backend | `0.0.0.0` | FastAPI bind host |
| `BACKEND_PORT` | backend | `8000` | FastAPI bind port |
| `DEBUG` | backend | `true` | Enable debug mode |
| `OLLAMA_BASE_URL` | backend | `http://localhost:11434` | Ollama API base URL |
| `OLLAMA_MODEL` | backend | `phi3` | Ollama model name |
| `ALLOWED_ORIGINS` | backend | `http://localhost:5173` | CORS allowed origins |
| `DATABASE_URL` | backend | `sqlite:///./analysis_history.db` | SQLite path |
| `VITE_API_BASE_URL` | frontend | `http://localhost:8000` | Backend URL for fetch calls |
| `VITE_APP_NAME` | frontend | `izone` | App display name |

> ⚠️ **Never commit `.env` files.** They are listed in `.gitignore`. Share configuration via `.env.example` only.

---

## API Reference

The FastAPI backend auto-generates Swagger docs at `http://localhost:8000/docs`.

### Core Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/upload` | Upload a PDF; extract text and build FAISS index |
| `POST` | `/batch-summarize` | Full pipeline: upload → chunk → batch LLM → final report |
| `POST` | `/start-batch` | Upload and prepare batches for manual step-by-step processing |
| `GET` | `/next-batch` | Process the next pending batch |
| `GET` | `/process-all` | Process all remaining batches at once |
| `GET` | `/final-summary` | Generate and validate the consolidated final report |
| `GET` | `/summarize` | Quick document summary using FAISS search |
| `GET` | `/extract` | Extract dates, deadlines, risks, decisions |
| `GET` | `/search?query=` | Semantic search over the indexed document |
| `POST` | `/compare` | Compare structure across two PDFs |
| `GET` | `/status` | Real-time processing status (poll during batch runs) |
| `GET` | `/logs` | All processing log entries |
| `GET` | `/results` | Partial or complete batch results |
| `GET` | `/insights` | Flattened batch insights for UI rendering |
| `GET` | `/evidence` | Full structured batch results including source chunks |
| `GET` | `/history` | List all saved analysis records |
| `GET` | `/history/{id}` | Get full detail for one history record |
| `DELETE` | `/history/{id}` | Delete a history record |
| `POST` | `/reset_index` | Clear the in-memory FAISS index |

---

## Contributing

1. Fork the repository
2. Create a feature branch: `git checkout -b feat/your-feature`
3. Make your changes and commit: `git commit -m "feat: add your feature"`
4. Push to your branch: `git push origin feat/your-feature`
5. Open a Pull Request

### Commit Convention

This project follows [Conventional Commits](https://www.conventionalcommits.org/):

| Prefix | Use for |
|---|---|
| `feat:` | New features |
| `fix:` | Bug fixes |
| `chore:` | Build, tooling, config changes |
| `docs:` | Documentation updates |
| `refactor:` | Code restructuring (no behaviour change) |
| `style:` | Formatting, whitespace |

---

## License

This project is private. All rights reserved.
