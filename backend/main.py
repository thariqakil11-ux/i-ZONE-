from fastapi.middleware.cors import CORSMiddleware
from fastapi import BackgroundTasks, FastAPI, File, Form, UploadFile
from fastapi.responses import JSONResponse
import os
import shutil
import time
import sqlite3
import json
import uuid
from datetime import datetime
from utils import (
    extract_text, chunk_text, create_index, search, ask_ollama,
    extract_sections, chunks_store, reset_index, create_batches,
    get_model, safe_ask, select_chunks, dedupe_chunks, select_high_signal_chunks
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
DB_PATH = "analysis_history.db"

def init_db():
    con = sqlite3.connect(DB_PATH)
    con.execute("""
        CREATE TABLE IF NOT EXISTS history (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            filename  TEXT,
            timestamp TEXT,
            total_batches INTEGER,
            total_chunks  INTEGER,
            batch_summaries TEXT,
            final_report    TEXT
        )
    """)
    con.commit()
    con.close()

def save_to_db(filename, total_batches, total_chunks, batch_summaries, final_report):
    con = sqlite3.connect(DB_PATH)
    con.execute(
        "INSERT INTO history (filename, timestamp, total_batches, total_chunks, batch_summaries, final_report) VALUES (?,?,?,?,?,?)",
        (filename, datetime.now().isoformat(), total_batches, total_chunks,
         json.dumps(batch_summaries), final_report)
    )
    con.commit()
    con.close()

init_db()


def _is_pdf(file: UploadFile) -> bool:
    return bool(file.filename and file.filename.lower().endswith(".pdf"))


# -------- UPLOAD & PROCESS PDF --------
@app.post("/upload")
async def upload_pdf(file: UploadFile = File(...)):
    if not _is_pdf(file):
        return JSONResponse({"error": "Only .pdf files are supported."}, status_code=400)

    file_path = f"temp_{os.path.basename(file.filename or 'upload.pdf')}"

    try:
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        text = extract_text(file_path)

        if len(text.strip()) < 100:
            return {"error": "Text extraction failed (maybe scanned PDF)"}

        chunks = chunk_text(text)
        reset_index()
        try:
            create_index(chunks)
        except Exception as e:
            return {"error": "Failed to create vector index: " + str(e)}

        return {"message": "Document processed successfully", "chunks": len(chunks)}
    finally:
        if os.path.exists(file_path):
            os.remove(file_path)


# -------- INDEX RESET --------
@app.post("/reset_index")
def reset_index_endpoint():
    reset_index()
    return {"message": "Index reset; upload a new PDF to re-index."}


# -------- SUMMARIZE --------
@app.get("/summarize")
def summarize():
    # broad coverage
    initial_chunks = chunks_store[:6]

    # important parts
    relevant_chunks = search("important points decisions risks summary", top_k=3)

    all_chunks = initial_chunks + relevant_chunks

    prompt = f"""
    Summarize this document clearly in bullet points:

    {all_chunks}
    """

    result = ask_ollama(prompt)
    return {"summary": result}


# -------- EXTRACT IMPORTANT INFO --------
@app.get("/extract")
def extract_info():
    relevant_chunks = search("dates deadlines risks decisions key info", top_k=4)

    prompt = f"""
    Extract the following:

    - Important Dates
    - Deadlines
    - Key Decisions
    - Risks

    Return in clean bullet format.

    Content:
    {relevant_chunks}
    """

    result = ask_ollama(prompt)
    return {"data": result}


# -------- SEARCH DOCUMENT --------
@app.get("/search")
def search_doc(query: str):
    results = search(query, top_k=3)

    prompt = f"""
    Answer the user's query using ONLY the document excerpts below.
    Strict rules:
    - Cite only facts, numbers, dates, and terms explicitly present in the excerpts.
    - If the requested information is NOT present in the excerpts, reply clearly: "Not found in the provided document."
    - Do NOT guess, fabricate, or map unrelated headings/IDs to the question.

    Query: "{query}"

    Document Excerpts:
    {results}
    """

    answer = ask_ollama(prompt)

    return {
        "query": query,
        "results": answer
    }


# -------- BATCH PROCESSING --------

@app.get("/batch-status")
def batch_status():
    return {
        "current": batch_data["current"],
        "total": len(batch_data["batches"]),
        "completed": len(batch_data["results"])
    }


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


def _run_batch_job(job_id: str, filename: str, all_chunks: list[str], mode: str):
    global processing_status, logs, batch_data
    job = jobs[job_id]
    pipeline_start = time.time()

    try:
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

        job["result"] = {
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
        text = extract_text(file_path)
    finally:
        if os.path.exists(file_path):
            os.remove(file_path)

    if len(text.strip()) < 100:
        return {"error": "Text extraction failed (scanned/image PDF?)"}

    chunks = chunk_text(text)
    estimated_chunks = min(len(chunks), 24) if (normalized_mode == "fast" and len(chunks) > 10) else len(chunks)
    estimated_batches = max(1, (estimated_chunks + 2) // 3)

    job_id = uuid.uuid4().hex[:12]
    jobs[job_id] = {
        "job_id": job_id,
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

    background_tasks.add_task(_run_batch_job, job_id, file.filename or "document.pdf", chunks, normalized_mode)

    return JSONResponse(
        {
            "job_id": job_id,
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
async def compare_docs(files: list[UploadFile]):
    docs_sections = []

    for file in files:
        if not _is_pdf(file):
            return JSONResponse({"error": f"Only .pdf files are supported ({file.filename})."}, status_code=400)

        file_path = f"temp_{os.path.basename(file.filename or 'compare.pdf')}"
        try:
            with open(file_path, "wb") as buffer:
                shutil.copyfileobj(file.file, buffer)

            text = extract_text(file_path)
            sections = extract_sections(text)
            docs_sections.append(sections)
        finally:
            if os.path.exists(file_path):
                os.remove(file_path)

    if not docs_sections:
        return {"common_sections": [], "anomalies": []}

    # Find common sections (less strict: present in at least N-1 docs)
    from collections import Counter

    all_sections = [sec for doc in docs_sections for sec in doc]
    counts = Counter(all_sections)
    min_count = len(docs_sections) if len(docs_sections) <= 2 else len(docs_sections) - 1
    common = [sec for sec, count in counts.items() if count >= min_count]

    # Find anomalies
    common_set = set(common)
    anomalies = []
    for i, sec in enumerate(docs_sections):
        diff = set(sec) - common_set
        if diff:
            anomalies.append({
                "doc_index": i,
                "unique_sections": list(diff)
            })

    return {
        "common_sections": list(common),
        "anomalies": anomalies
    }
