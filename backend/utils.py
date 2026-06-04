import fitz
import faiss
import numpy as np
import requests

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
def chunk_text(text, chunk_size=1000):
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


def create_batches(chunks, batch_size=4):
    return [chunks[i:i+batch_size] for i in range(0, len(chunks), batch_size)]


# -------- OLLAMA EMBEDDINGS --------
def get_embedding(text):
    try:
        response = requests.post(
            "http://localhost:11434/api/embeddings",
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


# -------- CREATE INDEX --------
def create_index(chunks):
    global index, chunks_store, already_indexed

    if already_indexed:
        print("Already indexed, skipping...")
        return

    chunks_store = chunks
    embeddings = []

    for i, chunk in enumerate(chunks):
        print(f"Processing chunk {i+1}/{len(chunks)}")
        emb = get_embedding(chunk)
        embeddings.append(emb)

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
    if task == "extract":
        return "gemma2:2b"
    elif task == "final":
        return "llama3.2:3b"
    elif task == "validate":
        return "llama3.2:3b"

    return "llama3.2:3b"


def ask_ollama(prompt, model="llama3.2:3b"):
    try:
        response = requests.post(
            "http://localhost:11434/api/generate",
            json={
                "model": model,
                "prompt": prompt,
                "stream": False
            },
            timeout=120
        )
        response.raise_for_status()

        return response.json()["response"]

    except Exception as e:
        print(f"[ERROR] {model}: {e}")
        return "Error"


def safe_ask(prompt, task):
    model = get_model(task)
    result = ask_ollama(prompt, model)

    if "Error" in result:
        print("[FALLBACK] Switching to gemma")
        return ask_ollama(prompt, "gemma2:2b")

    return result
