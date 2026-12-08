import json
from utils import ask_ollama_json, load_document_index, search_document_with_evidence

WORKFLOW_CONFIGS = {
    "contract_risk": {
        "title": "Contract Risk Analyzer",
        "query": "risky clauses penalties termination conditions liability indemnification missing protections",
        "keys": ("risky_clauses", "penalties", "termination_conditions", "missing_protections"),
        "schema_hint": (
            'risky_clauses ([{"clause","severity","impact","page"}]), '
            'penalties ([{"trigger","amount","page"}]), '
            'termination_conditions ([{"condition","notice_period","page"}]), '
            'missing_protections ([{"protection","recommendation"}])'
        ),
    },
    "compliance": {
        "title": "Compliance Analyzer",
        "query": "regulatory obligations standards ISO SOC2 GDPR data residency deadlines compliance audit",
        "keys": ("regulatory_obligations", "deadlines", "compliance_gaps"),
        "schema_hint": (
            'regulatory_obligations ([{"standard","requirement","page"}]), '
            'deadlines ([{"date","obligation","page"}]), '
            'compliance_gaps ([{"gap","severity","recommendation"}])'
        ),
    },
    "project_actions": {
        "title": "Meeting / Project Action Analyzer",
        "query": "decisions approvals responsibilities owners action items tasks deadlines milestones",
        "keys": ("decisions", "responsibilities", "action_items", "deadlines"),
        "schema_hint": (
            'decisions ([{"decision","status","page"}]), '
            'responsibilities ([{"owner","responsibility","page"}]), '
            'action_items ([{"task","owner","due_date","page"}]), '
            'deadlines ([{"date","milestone","page"}])'
        ),
    },
    "due_diligence": {
        "title": "Due Diligence Analyzer",
        "query": "inconsistencies missing information financial risks liabilities obligations penalties",
        "keys": ("inconsistencies", "missing_information", "financial_risks", "key_obligations"),
        "schema_hint": (
            'inconsistencies ([{"issue","detail","page"}]), '
            'missing_information ([{"item","impact"}]), '
            'financial_risks ([{"risk","exposure","page"}]), '
            'key_obligations ([{"party","obligation","page"}])'
        ),
    },
}


def run_document_workflow(document_id: str, filename: str, workflow_id: str) -> dict:
    """Execute a predefined intelligence workflow and return structured results with sources."""
    cfg = WORKFLOW_CONFIGS.get(workflow_id)
    if not cfg:
        return {"error": f"Unknown workflow: {workflow_id}"}

    evidence = search_document_with_evidence(document_id, cfg["query"], top_k=4)
    if not evidence:
        return {"error": "Document index not found."}

    excerpts = "\n\n".join(
        f"[Page {ev['page']} · Chunk {ev['chunk_index']} · Section: {ev.get('section', 'General')}]\n{ev['text']}"
        for ev in evidence
    )[:2400]

    prompt = f"""
Run "{cfg['title']}" on the document "{filename}".
Return ONLY valid JSON with:
- "summary": concise 2-sentence executive finding
- {cfg['schema_hint']}
Only use facts explicitly in the excerpts. Use [] if none.

Excerpts:
{excerpts}
"""
    raw = ask_ollama_json(prompt, num_predict=560)
    results = {}
    for key in cfg["keys"]:
        val = raw.get(key)
        if isinstance(val, list):
            results[key] = [x if isinstance(x, dict) else {"detail": str(x)} for x in val if x]
        else:
            results[key] = []

    summary = raw.get("summary") if isinstance(raw.get("summary"), str) else ""
    if not summary:
        summary = f"Completed {cfg['title']} across {len(evidence)} high-signal sections of {filename}."

    sources = [
        {
            "source": filename,
            "page": ev["page"],
            "chunk_index": ev["chunk_index"],
            "section": ev.get("section", "General"),
            "strength": ev["strength"],
            "score": ev.get("rerank_score", ev["score"]),
            "snippet": ev["text"][:220].strip() + ("..." if len(ev["text"]) > 220 else ""),
        }
        for ev in evidence
    ]

    return {
        "document_id": document_id,
        "filename": filename,
        "workflow_id": workflow_id,
        "title": cfg["title"],
        "summary": summary,
        "results": results,
        "sources": sources,
    }


def build_knowledge_graph(document_id: str, filename: str, structured: dict) -> dict:
    """Extract entities, recurring mentions, page links, and typed relationships."""
    _, doc_chunks = load_document_index(document_id)
    doc_chunks = doc_chunks or []
    excerpts = "\n\n".join(
        f"[Page {c.get('page', 1)} · {c.get('section', 'General')}]\n{c.get('text', '')}"
        for c in doc_chunks[:4]
    )[:2400]

    prompt = f"""
Extract a Document Knowledge Graph from "{filename}" as ONLY valid JSON:
- "nodes": list of {{"id": "n1", "label": "Entity or Fact", "type": "Company|Vendor|Person|Obligation|Deadline|Penalty|Amount|Location", "page": 1}}
- "edges": list of {{"source": "n1", "target": "n2", "relation": "has contract with|must deliver by|subject to|obligated to|located in", "page": 1, "clause": "short clause"}}
Include 8-14 meaningful nodes and relationships connecting parties, obligations, clauses, and deadlines.

Excerpts:
{excerpts}
"""
    raw = ask_ollama_json(prompt, num_predict=620)
    raw_nodes = raw.get("nodes") if isinstance(raw.get("nodes"), list) else []
    raw_edges = raw.get("edges") if isinstance(raw.get("edges"), list) else []

    nodes = []
    seen_ids = set()
    for n in raw_nodes:
        if not isinstance(n, dict) or not n.get("label"):
            continue
        nid = str(n.get("id") or n["label"]).strip()[:32]
        if nid in seen_ids:
            continue
        seen_ids.add(nid)
        label = str(n["label"]).strip()
        # Count recurring mentions & pages across all chunks
        pages_found = sorted({
            int(c.get("page", 1))
            for c in doc_chunks
            if label.lower() in str(c.get("text", "")).lower()
        })
        if not pages_found:
            pages_found = [int(n.get("page") or 1)]
        mentions = sum(
            str(c.get("text", "")).lower().count(label.lower())
            for c in doc_chunks
        )
        nodes.append({
            "id": nid,
            "label": label,
            "type": str(n.get("type") or "Entity").strip(),
            "pages": pages_found,
            "frequency": max(1, mentions),
        })

    if len(nodes) < 3 and structured:
        doc_nid = "doc_root"
        if doc_nid not in seen_ids:
            seen_ids.add(doc_nid)
            nodes.append({"id": doc_nid, "label": filename, "type": "Document", "pages": [1], "frequency": 1})
        for ent in (structured.get("entities") or [])[:4]:
            lbl = ent.get("name")
            if lbl:
                eid = f"ent_{len(nodes)}"
                nodes.append({"id": eid, "label": str(lbl), "type": str(ent.get("type", "Company")), "pages": [1], "frequency": 1})
                raw_edges.append({"source": doc_nid, "target": eid, "relation": "mentions", "page": 1, "clause": ""})
        for dt in (structured.get("dates") or [])[:3]:
            lbl = dt.get("date")
            if lbl:
                did = f"date_{len(nodes)}"
                pg = int(dt.get("page") or 1)
                nodes.append({"id": did, "label": str(lbl), "type": "Deadline", "pages": [pg], "frequency": 1})
                raw_edges.append({"source": doc_nid, "target": did, "relation": "due on", "page": pg, "clause": dt.get("label", "")})

    valid_ids = {n["id"] for n in nodes}
    edges = []
    for e in raw_edges:
        if not isinstance(e, dict):
            continue
        src = str(e.get("source") or "").strip()
        tgt = str(e.get("target") or "").strip()
        if src in valid_ids and tgt in valid_ids and src != tgt:
            edges.append({
                "source": src,
                "target": tgt,
                "relation": str(e.get("relation") or "related to").strip(),
                "page": int(e.get("page") or 1),
                "clause": str(e.get("clause") or "").strip(),
            })

    recurring = sorted(
        [n for n in nodes if n["frequency"] >= 2 or len(n["pages"]) >= 2],
        key=lambda x: x["frequency"],
        reverse=True,
    )[:6]

    return {
        "document_id": document_id,
        "filename": filename,
        "nodes": nodes[:14],
        "edges": edges[:22],
        "recurring_entities": recurring,
    }
