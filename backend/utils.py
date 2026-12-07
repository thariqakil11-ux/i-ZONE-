import fitz
import faiss
import numpy as np
import requests

OLLAMA_BASE_URL = "http://127.0.0.1:11434"
_session = requests.Session()

chunks_store = []
index = None
already_indexed = False


# -------- PDF TEXT EXTRACTION --------
def extract_text(pdf_path):
    doc = fitz.open(pdf_path)
    text = ""
    for page in doc:
        text += page.get_text()
    return text


# -------- CHUNKING --------
def chunk_text(text, chunk_size=1500):
    chunks = [text[i:i+chunk_size] for i in range(0, len(text), chunk_size)]
    return chunks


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
    try:
        response = _session.post(
            f"{OLLAMA_BASE_URL}/api/embeddings",
            json={
                "model": "nomic-embed-text",
                "prompt": text
            },
            timeout=30  # prevents hanging
        )
        return response.json()["embedding"]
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


def ask_ollama(prompt, model="gemma3:1b", num_predict=240):
    try:
        response = _session.post(
            f"{OLLAMA_BASE_URL}/api/generate",
            json={
                "model": model,
                "prompt": prompt,
                "stream": False,
                "keep_alive": "15s",
                "options": {
                    "num_predict": num_predict,
                    "num_ctx": 1536,
                    "temperature": 0.0
                }
            },
            timeout=300
        )
        response.raise_for_status()

        return response.json()["response"]

    except Exception as e:
        print(f"[ERROR] {model}: {e}")
        return "Error"


def safe_ask(prompt, task):
    model = get_model(task)
    num_predict = 300 if task == "extract" else 340
    result = ask_ollama(prompt, model, num_predict=num_predict)

    if "Error" in result and model != "gemma2:2b":
        print("[FALLBACK] Switching to gemma2:2b")
        return ask_ollama(prompt, "gemma2:2b", num_predict=num_predict)

    return result
