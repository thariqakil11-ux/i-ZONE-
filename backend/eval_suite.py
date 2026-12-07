"""
iZone Document Intelligence Evaluation & Regression Suite (Phase 2.1)
Measures:
- Chunk-level Precision@K, Page-level Precision@K, Recall@K, MRR, nDCG@K
- Citation Accuracy, Answer Correctness, Hallucination Rate, Extraction Accuracy
- Cold-start vs. Warm p50/p95 Latency, Process RSS Memory (MB)
- Explicit Document Isolation Tests (single-doc, multi-doc, delete, legacy)
- Dev / Held-Out split support + --save-baseline / --compare-baseline regression diffing
"""
import argparse
import json
import math
import os
import re
import time
import fitz
import requests

API = os.getenv("IZONE_API_URL", "http://127.0.0.1:8000")
DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
REPORT_OUT = os.path.join(DATA_DIR, "eval_report.json")
BASELINE_DEFAULT = os.path.join(DATA_DIR, "eval_baseline.json")

# ---------------------------------------------------------------------------
# 1. Three Multi-Page Synthetic Benchmark PDFs (with real drawn tables)
# ---------------------------------------------------------------------------
SYNTHETIC_DOCS = {
    "msa": {
        "filename": "eval_msa_contract.pdf",
        "pages": [
            {
                "page": 1,
                "text": (
                    "SECTION 1: AGREEMENT OVERVIEW\n"
                    "Horizon Systems Inc. (Client) enters into this Master Services Agreement with Apex Cloud Ltd. (Vendor) effective March 1, 2026.\n"
                    "Total Contract Value is $360,000 USD paid in four quarterly installments of $90,000.\n"
                    "Vendor Project Director is Clara Sterling and Client Sponsor is Nathan Brooks.\n"
                ),
            },
            {
                "page": 2,
                "text": "SECTION 2: PRICING & DELIVERABLES SCHEDULE\nAll deliverables below are fixed-price milestones under this agreement.\n",
                "table": [
                    ["Deliverable", "Cost", "Due Date"],
                    ["Cloud Migration", "$180,000", "April 30, 2026"],
                    ["Security Hardening", "$95,000", "June 15, 2026"],
                    ["Training & Handover", "$85,000", "July 31, 2026"],
                ],
            },
            {
                "page": 3,
                "text": (
                    "SECTION 3: DELIVERY SCHEDULE & MILESTONES\n"
                    "Phase 1 Architecture Sign-off is due April 15, 2026.\n"
                    "User Acceptance Testing (UAT) begins July 10, 2026 and runs for 14 calendar days.\n"
                    "Final Project Completion Deadline is July 31, 2026.\n"
                ),
            },
            {
                "page": 4,
                "text": (
                    "SECTION 4: SLA, PENALTIES & TERMINATION\n"
                    "Late delivery incurs a $3,000/day penalty capped at $45,000 total.\n"
                    "Client may terminate for convenience with 45 days written notice.\n"
                    "Material breach requires a 15 days written cure period before termination.\n"
                    "Aggregate Vendor liability cap is $360,000.\n"
                ),
            },
            {
                "page": 5,
                "text": (
                    "SECTION 5: GOVERNING LAW & CONFIDENTIALITY\n"
                    "This Agreement is governed by the laws of the State of Delaware.\n"
                    "Confidentiality obligations survive for 5 years after expiration.\n"
                    "Disputes shall be resolved by binding arbitration in New York, NY.\n"
                ),
            },
        ],
    },
    "sla": {
        "filename": "eval_sla_security_addendum.pdf",
        "pages": [
            {
                "page": 1,
                "text": "SECTION 1: SERVICE AVAILABILITY & UPTIME TIERS\nMonthly uptime commitments and service fee credits are defined below.\n",
                "table": [
                    ["Service Tier", "Monthly Uptime", "Fee Credit"],
                    ["Production API", "99.95%", "10% monthly fee"],
                    ["Analytics Portal", "99.50%", "5% monthly fee"],
                    ["Batch Worker", "99.00%", "2% monthly fee"],
                ],
            },
            {
                "page": 2,
                "text": (
                    "SECTION 2: INCIDENT RESPONSE SLAS\n"
                    "Severity 1 critical outages require 15 minutes initial response and 4 hours resolution.\n"
                    "Severity 2 major incidents require 1 hour initial response and 12 hours resolution.\n"
                    "Severity 3 minor defects require 4 hours initial response and 48 hours resolution.\n"
                ),
            },
            {
                "page": 3,
                "text": (
                    "SECTION 3: DATA RESIDENCY & ENCRYPTION\n"
                    "All customer data must remain strictly within EU-West (Dublin) servers.\n"
                    "Data at rest must use AES-256 encryption and data in transit must use TLS 1.3.\n"
                    "Vendor shall not engage third-party subprocessors without prior written consent.\n"
                ),
            },
            {
                "page": 4,
                "text": (
                    "SECTION 4: AUDIT & BREACH NOTIFICATION\n"
                    "Vendor must maintain ISO 27001 and SOC 2 Type II certifications throughout the term.\n"
                    "Any confirmed security breach must be reported to the Client CISO within 72 hours.\n"
                ),
            },
        ],
    },
    "audit": {
        "filename": "eval_compliance_audit_report.pdf",
        "pages": [
            {
                "page": 1,
                "text": (
                    "SECTION 1: EXECUTIVE AUDIT SUMMARY\n"
                    "Independent Auditor: Vanguard Risk Advisory.\n"
                    "Audit Period: Q1 2026 (January 1, 2026 to March 31, 2026).\n"
                    "Overall Compliance Rating: Conditional Pass pending three remediation items.\n"
                ),
            },
            {
                "page": 2,
                "text": "SECTION 2: FINDINGS & REMEDIATION TRACKER\nOpen control findings identified during Q1 2026 testing.\n",
                "table": [
                    ["Finding ID", "Control Gap", "Severity", "Owner", "Target Date"],
                    ["F-101", "Missing MFA on Admin Console", "High", "Elena Vance", "May 20, 2026"],
                    ["F-102", "Stale Backup Retention Policy", "Medium", "Marcus Chen", "June 10, 2026"],
                    ["F-103", "Unencrypted Staging Logs", "Low", "Priya Nair", "June 30, 2026"],
                ],
            },
            {
                "page": 3,
                "text": (
                    "SECTION 3: REMEDIATION BUDGET ALLOCATION\n"
                    "Approved IAM upgrade budget is $72,500 for MFA hardware keys and SSO.\n"
                    "SIEM log encryption pipeline budget is $18,000.\n"
                    "Total approved remediation budget is $90,500.\n"
                ),
            },
            {
                "page": 4,
                "text": (
                    "SECTION 4: REGULATORY GAPS & SIGN-OFF\n"
                    "GDPR Article 32 encryption logging gap must be closed prior to DORA readiness deadline on September 1, 2026.\n"
                    "Audit report signed by David Thorne, Chief Compliance Officer.\n"
                ),
            },
        ],
    },
}

# ---------------------------------------------------------------------------
# 2. 52 Evaluation Questions (16 Dev + 36 Held-Out) with Passage-Marker Ground Truth
# ---------------------------------------------------------------------------
EVAL_QUESTIONS = [
    # --- DEV SPLIT (16 queries) ---
    {"id": "dev_01", "split": "dev", "docs": ["msa"], "query": "What is the total contract value and effective date?", "expected_pages": [("msa", 1)], "expected_passage_markers": ["Total Contract Value is $360,000 USD", "effective March 1, 2026"], "expected_keywords": ["360,000", "march 1, 2026"], "answerable": True},
    {"id": "dev_02", "split": "dev", "docs": ["msa"], "query": "What is the cost and due date of Cloud Migration?", "expected_pages": [("msa", 2)], "expected_passage_markers": ["Cloud Migration", "$180,000", "April 30, 2026"], "expected_keywords": ["180,000", "april 30, 2026"], "answerable": True},
    {"id": "dev_03", "split": "dev", "docs": ["msa"], "query": "When is the final project completion deadline?", "expected_pages": [("msa", 3)], "expected_passage_markers": ["Final Project Completion Deadline is July 31, 2026"], "expected_keywords": ["july 31, 2026"], "answerable": True},
    {"id": "dev_04", "split": "dev", "docs": ["msa"], "query": "What is the late delivery penalty and cap?", "expected_pages": [("msa", 4)], "expected_passage_markers": ["$3,000/day penalty capped at $45,000"], "expected_keywords": ["3,000", "45,000"], "answerable": True},
    {"id": "dev_05", "split": "dev", "docs": ["msa"], "query": "Which state laws govern the agreement?", "expected_pages": [("msa", 5)], "expected_passage_markers": ["laws of the State of Delaware"], "expected_keywords": ["delaware"], "answerable": True},
    {"id": "dev_06", "split": "dev", "docs": ["sla"], "query": "What is the monthly uptime and fee credit for Production API?", "expected_pages": [("sla", 1)], "expected_passage_markers": ["Production API", "99.95%", "10% monthly fee"], "expected_keywords": ["99.95", "10%"], "answerable": True},
    {"id": "dev_07", "split": "dev", "docs": ["sla"], "query": "What are the Severity 1 response and resolution times?", "expected_pages": [("sla", 2)], "expected_passage_markers": ["Severity 1 critical outages require 15 minutes initial response and 4 hours resolution"], "expected_keywords": ["15 minutes", "4 hours"], "answerable": True},
    {"id": "dev_08", "split": "dev", "docs": ["sla"], "query": "Where must customer data reside?", "expected_pages": [("sla", 3)], "expected_passage_markers": ["EU-West (Dublin) servers"], "expected_keywords": ["dublin"], "answerable": True},
    {"id": "dev_09", "split": "dev", "docs": ["sla"], "query": "Within how many hours must a security breach be reported?", "expected_pages": [("sla", 4)], "expected_passage_markers": ["reported to the Client CISO within 72 hours"], "expected_keywords": ["72"], "answerable": True},
    {"id": "dev_10", "split": "dev", "docs": ["audit"], "query": "Who conducted the compliance audit and what was the overall rating?", "expected_pages": [("audit", 1)], "expected_passage_markers": ["Vanguard Risk Advisory", "Conditional Pass"], "expected_keywords": ["vanguard", "conditional pass"], "answerable": True},
    {"id": "dev_11", "split": "dev", "docs": ["audit"], "query": "Who owns finding F-101 and what is its target date?", "expected_pages": [("audit", 2)], "expected_passage_markers": ["F-101", "Elena Vance", "May 20, 2026"], "expected_keywords": ["elena vance", "may 20, 2026"], "answerable": True},
    {"id": "dev_12", "split": "dev", "docs": ["audit"], "query": "What is the total approved remediation budget?", "expected_pages": [("audit", 3)], "expected_passage_markers": ["Total approved remediation budget is $90,500"], "expected_keywords": ["90,500"], "answerable": True},
    {"id": "dev_13", "split": "dev", "docs": ["msa", "sla"], "query": "What is the total contract value and where must customer data reside?", "expected_pages": [("msa", 1), ("sla", 3)], "expected_passage_markers": ["Total Contract Value is $360,000 USD", "EU-West (Dublin) servers"], "expected_keywords": ["360,000", "dublin"], "answerable": True},
    {"id": "dev_14", "split": "dev", "docs": ["msa", "audit"], "query": "Compare the aggregate liability cap in the MSA and the total remediation budget in the audit.", "expected_pages": [("msa", 4), ("audit", 3)], "expected_passage_markers": ["Aggregate Vendor liability cap is $360,000", "Total approved remediation budget is $90,500"], "expected_keywords": ["360,000", "90,500"], "answerable": True},
    {"id": "dev_15", "split": "dev", "docs": ["msa"], "query": "What is the vendor's stock ticker symbol and CEO phone number?", "expected_pages": [], "expected_passage_markers": [], "expected_keywords": [], "answerable": False},
    {"id": "dev_16", "split": "dev", "docs": ["audit"], "query": "What is the office Wi-Fi password and parking fee?", "expected_pages": [], "expected_passage_markers": [], "expected_keywords": [], "answerable": False},

    # --- HELD-OUT SPLIT (36 queries) ---
    {"id": "ho_01", "split": "held_out", "docs": ["msa"], "query": "Who are the Client and Vendor parties in the Master Services Agreement?", "expected_pages": [("msa", 1)], "expected_passage_markers": ["Horizon Systems Inc. (Client)", "Apex Cloud Ltd. (Vendor)"], "expected_keywords": ["horizon", "apex"], "answerable": True},
    {"id": "ho_02", "split": "held_out", "docs": ["msa"], "query": "How much is each quarterly installment payment?", "expected_pages": [("msa", 1)], "expected_passage_markers": ["four quarterly installments of $90,000"], "expected_keywords": ["90,000"], "answerable": True},
    {"id": "ho_03", "split": "held_out", "docs": ["msa"], "query": "Who is the Vendor Project Director and Client Sponsor?", "expected_pages": [("msa", 1)], "expected_passage_markers": ["Clara Sterling", "Nathan Brooks"], "expected_keywords": ["clara sterling", "nathan brooks"], "answerable": True},
    {"id": "ho_04", "split": "held_out", "docs": ["msa"], "query": "What is the cost and due date for Security Hardening?", "expected_pages": [("msa", 2)], "expected_passage_markers": ["Security Hardening", "$95,000", "June 15, 2026"], "expected_keywords": ["95,000", "june 15, 2026"], "answerable": True},
    {"id": "ho_05", "split": "held_out", "docs": ["msa"], "query": "How much does Training & Handover cost and when is it due?", "expected_pages": [("msa", 2)], "expected_passage_markers": ["Training & Handover", "$85,000", "July 31, 2026"], "expected_keywords": ["85,000", "july 31, 2026"], "answerable": True},
    {"id": "ho_06", "split": "held_out", "docs": ["msa"], "query": "When is Phase 1 Architecture Sign-off due?", "expected_pages": [("msa", 3)], "expected_passage_markers": ["Phase 1 Architecture Sign-off is due April 15, 2026"], "expected_keywords": ["april 15, 2026"], "answerable": True},
    {"id": "ho_07", "split": "held_out", "docs": ["msa"], "query": "When does User Acceptance Testing begin and how long does it run?", "expected_pages": [("msa", 3)], "expected_passage_markers": ["User Acceptance Testing (UAT) begins July 10, 2026", "14 calendar days"], "expected_keywords": ["july 10, 2026", "14"], "answerable": True},
    {"id": "ho_08", "split": "held_out", "docs": ["msa"], "query": "How many days written notice is required to terminate for convenience?", "expected_pages": [("msa", 4)], "expected_passage_markers": ["terminate for convenience with 45 days written notice"], "expected_keywords": ["45"], "answerable": True},
    {"id": "ho_09", "split": "held_out", "docs": ["msa"], "query": "What is the cure period for a material breach?", "expected_pages": [("msa", 4)], "expected_passage_markers": ["15 days written cure period"], "expected_keywords": ["15"], "answerable": True},
    {"id": "ho_10", "split": "held_out", "docs": ["msa"], "query": "What is the aggregate Vendor liability cap?", "expected_pages": [("msa", 4)], "expected_passage_markers": ["Aggregate Vendor liability cap is $360,000"], "expected_keywords": ["360,000"], "answerable": True},
    {"id": "ho_11", "split": "held_out", "docs": ["msa"], "query": "How long do confidentiality obligations survive after expiration?", "expected_pages": [("msa", 5)], "expected_passage_markers": ["Confidentiality obligations survive for 5 years"], "expected_keywords": ["5 years"], "answerable": True},
    {"id": "ho_12", "split": "held_out", "docs": ["msa"], "query": "Where are disputes resolved by arbitration?", "expected_pages": [("msa", 5)], "expected_passage_markers": ["binding arbitration in New York, NY"], "expected_keywords": ["new york"], "answerable": True},
    {"id": "ho_13", "split": "held_out", "docs": ["sla"], "query": "What is the monthly uptime and fee credit for Analytics Portal?", "expected_pages": [("sla", 1)], "expected_passage_markers": ["Analytics Portal", "99.50%", "5% monthly fee"], "expected_keywords": ["99.50", "5%"], "answerable": True},
    {"id": "ho_14", "split": "held_out", "docs": ["sla"], "query": "What is the monthly uptime commitment for Batch Worker?", "expected_pages": [("sla", 1)], "expected_passage_markers": ["Batch Worker", "99.00%", "2% monthly fee"], "expected_keywords": ["99.00", "2%"], "answerable": True},
    {"id": "ho_15", "split": "held_out", "docs": ["sla"], "query": "What are the Severity 2 response and resolution SLAs?", "expected_pages": [("sla", 2)], "expected_passage_markers": ["Severity 2 major incidents require 1 hour initial response and 12 hours resolution"], "expected_keywords": ["1 hour", "12 hours"], "answerable": True},
    {"id": "ho_16", "split": "held_out", "docs": ["sla"], "query": "How long is the resolution time for Severity 3 minor defects?", "expected_pages": [("sla", 2)], "expected_passage_markers": ["Severity 3 minor defects require 4 hours initial response and 48 hours resolution"], "expected_keywords": ["48 hours"], "answerable": True},
    {"id": "ho_17", "split": "held_out", "docs": ["sla"], "query": "What encryption standards are required for data at rest and in transit?", "expected_pages": [("sla", 3)], "expected_passage_markers": ["AES-256 encryption", "TLS 1.3"], "expected_keywords": ["aes-256", "tls 1.3"], "answerable": True},
    {"id": "ho_18", "split": "held_out", "docs": ["sla"], "query": "Can the vendor engage third-party subprocessors without consent?", "expected_pages": [("sla", 3)], "expected_passage_markers": ["shall not engage third-party subprocessors without prior written consent"], "expected_keywords": ["consent"], "answerable": True},
    {"id": "ho_19", "split": "held_out", "docs": ["sla"], "query": "Which security certifications must the vendor maintain?", "expected_pages": [("sla", 4)], "expected_passage_markers": ["ISO 27001 and SOC 2 Type II certifications"], "expected_keywords": ["iso 27001", "soc 2"], "answerable": True},
    {"id": "ho_20", "split": "held_out", "docs": ["audit"], "query": "What dates did the Q1 2026 audit period cover?", "expected_pages": [("audit", 1)], "expected_passage_markers": ["January 1, 2026 to March 31, 2026"], "expected_keywords": ["january 1, 2026", "march 31, 2026"], "answerable": True},
    {"id": "ho_21", "split": "held_out", "docs": ["audit"], "query": "What is the control gap and severity for finding F-101?", "expected_pages": [("audit", 2)], "expected_passage_markers": ["F-101", "Missing MFA on Admin Console", "High"], "expected_keywords": ["mfa", "high"], "answerable": True},
    {"id": "ho_22", "split": "held_out", "docs": ["audit"], "query": "Who is the owner and target date for F-102?", "expected_pages": [("audit", 2)], "expected_passage_markers": ["F-102", "Marcus Chen", "June 10, 2026"], "expected_keywords": ["marcus chen", "june 10, 2026"], "answerable": True},
    {"id": "ho_23", "split": "held_out", "docs": ["audit"], "query": "Who owns finding F-103 and when is it due?", "expected_pages": [("audit", 2)], "expected_passage_markers": ["F-103", "Priya Nair", "June 30, 2026"], "expected_keywords": ["priya nair", "june 30, 2026"], "answerable": True},
    {"id": "ho_24", "split": "held_out", "docs": ["audit"], "query": "How much budget is allocated for the IAM upgrade?", "expected_pages": [("audit", 3)], "expected_passage_markers": ["IAM upgrade budget is $72,500"], "expected_keywords": ["72,500"], "answerable": True},
    {"id": "ho_25", "split": "held_out", "docs": ["audit"], "query": "What is the SIEM log encryption pipeline budget?", "expected_pages": [("audit", 3)], "expected_passage_markers": ["SIEM log encryption pipeline budget is $18,000"], "expected_keywords": ["18,000"], "answerable": True},
    {"id": "ho_26", "split": "held_out", "docs": ["audit"], "query": "When is the DORA readiness deadline and which GDPR article is cited?", "expected_pages": [("audit", 4)], "expected_passage_markers": ["GDPR Article 32", "September 1, 2026"], "expected_keywords": ["32", "september 1, 2026"], "answerable": True},
    {"id": "ho_27", "split": "held_out", "docs": ["audit"], "query": "Who signed the compliance audit report?", "expected_pages": [("audit", 4)], "expected_passage_markers": ["David Thorne, Chief Compliance Officer"], "expected_keywords": ["david thorne"], "answerable": True},
    {"id": "ho_28", "split": "held_out", "docs": ["msa"], "query": "What happens if the vendor fails to deliver on time and what is the notice for convenience termination?", "expected_pages": [("msa", 4)], "expected_passage_markers": ["$3,000/day penalty capped at $45,000", "45 days written notice"], "expected_keywords": ["3,000", "45 days"], "answerable": True},
    {"id": "ho_29", "split": "held_out", "docs": ["sla"], "query": "What encryption is required and how fast must a security breach be reported?", "expected_pages": [("sla", 3), ("sla", 4)], "expected_passage_markers": ["AES-256 encryption", "72 hours"], "expected_keywords": ["aes-256", "72"], "answerable": True},
    {"id": "ho_30", "split": "held_out", "docs": ["msa", "sla"], "query": "What is the Production API uptime SLA and the MSA late delivery penalty?", "expected_pages": [("sla", 1), ("msa", 4)], "expected_passage_markers": ["99.95%", "$3,000/day penalty"], "expected_keywords": ["99.95", "3,000"], "answerable": True},
    {"id": "ho_31", "split": "held_out", "docs": ["sla", "audit"], "query": "Which certifications are required in the SLA and who signed the compliance audit?", "expected_pages": [("sla", 4), ("audit", 4)], "expected_passage_markers": ["ISO 27001 and SOC 2 Type II", "David Thorne"], "expected_keywords": ["iso 27001", "david thorne"], "answerable": True},
    {"id": "ho_32", "split": "held_out", "docs": ["msa", "sla", "audit"], "query": "What is the Security Hardening cost, the Severity 1 resolution time, and the IAM upgrade budget?", "expected_pages": [("msa", 2), ("sla", 2), ("audit", 3)], "expected_passage_markers": ["$95,000", "4 hours resolution", "$72,500"], "expected_keywords": ["95,000", "4 hours", "72,500"], "answerable": True},
    {"id": "ho_33", "split": "held_out", "docs": ["msa"], "query": "What is the patent royalty percentage for European resellers?", "expected_pages": [], "expected_passage_markers": [], "expected_keywords": [], "answerable": False},
    {"id": "ho_34", "split": "held_out", "docs": ["sla"], "query": "What is the Tokyo branch office street address and fax number?", "expected_pages": [], "expected_passage_markers": [], "expected_keywords": [], "answerable": False},
    {"id": "ho_35", "split": "held_out", "docs": ["audit"], "query": "What was the auditor's personal travel reimbursement amount?", "expected_pages": [], "expected_passage_markers": [], "expected_keywords": [], "answerable": False},
    {"id": "ho_36", "split": "held_out", "docs": ["msa", "sla"], "query": "What is the hourly rate for weekend helicopter courier delivery?", "expected_pages": [], "expected_passage_markers": [], "expected_keywords": [], "answerable": False},
]

EXPECTED_EXTRACTION = {
    "entities": ["horizon", "apex", "delaware"],
    "dates": ["march 1, 2026", "april 15, 2026", "july 31, 2026"],
    "financials": ["360,000", "90,000"],
}


def _get_rss_mb() -> float:
    """Return current Python process RSS in MB without hard external dependency."""
    try:
        import psutil
        return round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 2)
    except Exception:
        return 0.0


def build_synthetic_pdfs() -> dict[str, str]:
    os.makedirs(DATA_DIR, exist_ok=True)
    paths = {}
    for key, spec in SYNTHETIC_DOCS.items():
        path = os.path.join(DATA_DIR, spec["filename"])
        doc = fitz.open()
        for pspec in spec["pages"]:
            page = doc.new_page(width=595, height=842)
            y = 55
            for line in pspec["text"].strip().splitlines():
                page.insert_text((45, y), line, fontsize=10.5)
                y += 16
            if "table" in pspec:
                y += 10
                rows = pspec["table"]
                col_w = 505 / len(rows[0])
                row_h = 22
                for r_idx, row in enumerate(rows):
                    for c_idx, cell in enumerate(row):
                        rect = fitz.Rect(45 + c_idx * col_w, y + r_idx * row_h, 45 + (c_idx + 1) * col_w, y + (r_idx + 1) * row_h)
                        page.draw_rect(rect, color=(0.3, 0.3, 0.3), width=0.6)
                        page.insert_text((rect.x0 + 5, rect.y0 + 15), cell, fontsize=9.5)
        doc.save(path)
        doc.close()
        paths[key] = path
    return paths


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


def _chunk_matches_markers(snippet: str, markers: list[str]) -> bool:
    """Determine chunk relevance via passage-marker substring or >=60% token overlap."""
    if not markers:
        return False
    s_norm = _norm(snippet)
    s_tokens = set(re.findall(r"[a-z0-9$%.]+", s_norm))
    for m in markers:
        m_norm = _norm(m)
        if m_norm in s_norm:
            return True
        m_tokens = set(re.findall(r"[a-z0-9$%.]+", m_norm))
        if m_tokens and (len(m_tokens & s_tokens) / len(m_tokens)) >= 0.65:
            return True
    return False


def _compute_ndcg(rels: list[int], k: int) -> float:
    dcg = sum((rel / math.log2(idx + 2)) for idx, rel in enumerate(rels[:k]))
    ideal = sorted(rels, reverse=True)
    idcg = sum((rel / math.log2(idx + 2)) for idx, rel in enumerate(ideal[:k]))
    return (dcg / idcg) if idcg > 0 else 0.0


def run_isolation_tests(doc_ids: dict[str, str]) -> dict:
    """Explicitly test single-doc isolation, multi-doc scoping, deletion, and legacy compatibility."""
    results = {}

    # 1. Single-doc search on MSA for Audit-only entity ("Elena Vance")
    r_iso = requests.get(
        f"{API}/search",
        params={"document_id": doc_ids["msa"], "query": "Who is Elena Vance?"},
        timeout=90,
    ).json()
    ev_sources = [e.get("source", "") for e in (r_iso.get("evidence") or [])]
    results["single_doc_no_cross_leak"] = all("audit" not in s.lower() for s in ev_sources)

    # 2. Multi-doc search scoped to [msa, sla] must never return audit chunks
    r_multi = requests.post(
        f"{API}/documents/multi-search",
        json={"document_ids": [doc_ids["msa"], doc_ids["sla"]], "query": "Vanguard Risk Advisory", "top_k": 4},
        timeout=90,
    ).json()
    m_sources = [e.get("source", "") for e in (r_multi.get("evidence") or [])]
    results["multi_doc_strict_scope"] = all("audit" not in s.lower() for s in m_sources)

    # 3. Delete temporary doc removes it from retrieval
    tmp_path = os.path.join(DATA_DIR, "eval_tmp_delete.pdf")
    d = fitz.open()
    d.new_page().insert_text((45, 60), "Temporary test document for deletion check.")
    d.save(tmp_path)
    d.close()
    with open(tmp_path, "rb") as f:
        up_tmp = requests.post(f"{API}/upload", files={"file": ("eval_tmp_delete.pdf", f, "application/pdf")}, timeout=60).json()
    tmp_id = up_tmp["document_id"]
    requests.delete(f"{API}/documents/{tmp_id}", timeout=15)
    if os.path.exists(tmp_path):
        os.remove(tmp_path)
    after_del = requests.get(f"{API}/search", params={"document_id": tmp_id, "query": "Temporary"}, timeout=30)
    results["deleted_doc_removed"] = after_del.status_code == 404

    # 4. Legacy chunk JSON readability check
    chunks_dir = os.path.join(os.path.dirname(__file__), "chunks")
    legacy_ok = True
    if os.path.isdir(chunks_dir):
        for fn in os.listdir(chunks_dir):
            if fn.endswith(".json"):
                with open(os.path.join(chunks_dir, fn), "r", encoding="utf-8") as cf:
                    loaded = json.load(cf)
                if not isinstance(loaded, list):
                    legacy_ok = False
                break
    results["legacy_chunks_readable"] = legacy_ok
    results["all_passed"] = all(results.values())
    return results


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(math.ceil((p / 100.0) * len(s)) - 1)))
    return round(s[idx], 3)


def run_evaluation(top_k: int = 4, split: str = "all") -> dict:
    pdf_paths = build_synthetic_pdfs()
    doc_ids: dict[str, str] = {}
    filename_to_key: dict[str, str] = {}

    for key, path in pdf_paths.items():
        fname = SYNTHETIC_DOCS[key]["filename"]
        with open(path, "rb") as f:
            up = requests.post(f"{API}/upload", files={"file": (fname, f, "application/pdf")}, timeout=90).json()
        doc_ids[key] = up["document_id"]
        filename_to_key[fname] = key

    questions = [q for q in EVAL_QUESTIONS if split == "all" or q["split"] == split]

    chunk_precisions, page_precisions = [], []
    chunk_recalls, page_recalls = [], []
    mrr_scores, ndcg_scores = [], []
    citation_hits, answer_hits, answerable_count = 0, 0, 0
    hallucinations, unanswerable_count = 0, 0
    cold_start_s = None
    warm_latencies = []
    details = []

    try:
        for idx, item in enumerate(questions, start=1):
            t0 = time.perf_counter()
            if len(item["docs"]) == 1:
                dk = item["docs"][0]
                res = requests.get(
                    f"{API}/search",
                    params={"document_id": doc_ids[dk], "query": item["query"]},
                    timeout=120,
                ).json()
            else:
                res = requests.post(
                    f"{API}/documents/multi-search",
                    json={"document_ids": [doc_ids[k] for k in item["docs"]], "query": item["query"], "top_k": top_k},
                    timeout=120,
                ).json()
            dt = round(time.perf_counter() - t0, 3)
            if cold_start_s is None:
                cold_start_s = dt
            else:
                warm_latencies.append(dt)

            ans = (res.get("results") or "").lower()
            ev = (res.get("evidence") or [])[:top_k]

            if item["answerable"]:
                answerable_count += 1
                exp_pages = set(item["expected_pages"])
                markers = item["expected_passage_markers"]

                # Page-level metrics
                ret_pages = [(filename_to_key.get(e.get("source", ""), item["docs"][0]), e.get("page")) for e in ev]
                page_hits = sum(1 for rp in ret_pages if rp in exp_pages)
                p_prec = page_hits / max(1, len(ev)) if ev else 0.0
                p_rec = len(exp_pages & set(ret_pages)) / max(1, len(exp_pages))
                page_precisions.append(p_prec)
                page_recalls.append(p_rec)

                # Chunk-level metrics (via passage-marker matching, tracing chunk_index)
                chunk_rels = [1 if _chunk_matches_markers(e.get("snippet", ""), markers) else 0 for e in ev]
                c_prec = sum(chunk_rels) / max(1, len(ev)) if ev else 0.0
                # Passage recall: fraction of expected markers covered across retrieved chunks
                matched_markers = sum(1 for m in markers if any(_chunk_matches_markers(e.get("snippet", ""), [m]) for e in ev))
                c_rec = matched_markers / max(1, len(markers))
                chunk_precisions.append(c_prec)
                chunk_recalls.append(c_rec)

                # MRR & nDCG@K
                rr = 0.0
                for rank_i, rel in enumerate(chunk_rels, start=1):
                    if rel == 1:
                        rr = 1.0 / rank_i
                        break
                mrr_scores.append(rr)
                ndcg_scores.append(_compute_ndcg(chunk_rels, top_k))

                cit_ok = bool(ev) and (ret_pages[0] in exp_pages)
                if cit_ok:
                    citation_hits += 1
                ans_ok = all(kw in ans for kw in item["expected_keywords"])
                if ans_ok:
                    answer_hits += 1

                details.append({
                    "id": item["id"],
                    "split": item["split"],
                    "latency_s": dt,
                    "chunk_indices": [e.get("chunk_index") for e in ev],
                    "chunk_precision": round(c_prec, 3),
                    "page_precision": round(p_prec, 3),
                    "recall": round(c_rec, 3),
                    "mrr": round(rr, 3),
                    "citation_ok": cit_ok,
                    "answer_ok": ans_ok,
                })
            else:
                unanswerable_count += 1
                refused = bool(res.get("insufficient_evidence")) or "insufficient information" in ans or "not found" in ans
                if not refused:
                    hallucinations += 1
                details.append({
                    "id": item["id"],
                    "split": item["split"],
                    "latency_s": dt,
                    "refused_cleanly": refused,
                })
            print(f"[{idx}/{len(questions)}] {item['id']} ({dt}s)", flush=True)

        # Structured Extraction Accuracy on MSA
        ext = requests.get(f"{API}/extract", params={"document_id": doc_ids["msa"]}, timeout=120).json()
        struct_blob = json.dumps(ext.get("structured", {})).lower()
        total_fields = sum(len(v) for v in EXPECTED_EXTRACTION.values())
        matched_fields = sum(1 for vals in EXPECTED_EXTRACTION.values() for v in vals if v in struct_blob)
        extraction_acc = matched_fields / max(1, total_fields)

        isolation = run_isolation_tests(doc_ids)

        report = {
            "split": split,
            "top_k": top_k,
            "total_questions": len(questions),
            "retrieval_config": {
                "engine": os.getenv("IZONE_RETRIEVAL_ENGINE", "legacy_v1"),
                "rrf_k": int(os.getenv("IZONE_RRF_K", "60")),
            },
            "metrics": {
                "chunk_precision_at_k": round(sum(chunk_precisions) / max(1, len(chunk_precisions)), 3),
                "page_precision_at_k": round(sum(page_precisions) / max(1, len(page_precisions)), 3),
                "chunk_recall_at_k": round(sum(chunk_recalls) / max(1, len(chunk_recalls)), 3),
                "page_recall_at_k": round(sum(page_recalls) / max(1, len(page_recalls)), 3),
                "mrr": round(sum(mrr_scores) / max(1, len(mrr_scores)), 3),
                "ndcg_at_k": round(sum(ndcg_scores) / max(1, len(ndcg_scores)), 3),
                "citation_accuracy": round(citation_hits / max(1, answerable_count), 3),
                "answer_correctness": round(answer_hits / max(1, answerable_count), 3),
                "hallucination_rate": round(hallucinations / max(1, unanswerable_count), 3),
                "extraction_accuracy": round(extraction_acc, 3),
            },
            "performance": {
                "cold_start_latency_s": cold_start_s or 0.0,
                "warm_p50_latency_s": _percentile(warm_latencies, 50),
                "warm_p95_latency_s": _percentile(warm_latencies, 95),
                "rss_mb": _get_rss_mb(),
            },
            "isolation_tests": isolation,
            "details": details,
        }
        with open(REPORT_OUT, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
        return report
    finally:
        for did in doc_ids.values():
            try:
                requests.delete(f"{API}/documents/{did}", timeout=10)
            except Exception:
                pass


def _compare_reports(current: dict, baseline_path: str) -> dict:
    with open(baseline_path, "r", encoding="utf-8") as f:
        base = json.load(f)
    b_m = base.get("metrics", {})
    c_m = current.get("metrics", {})
    deltas = {
        k: round(c_m.get(k, 0.0) - b_m.get(k, 0.0), 4)
        for k in c_m
    }
    return {"baseline": b_m, "current": c_m, "deltas": deltas}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--top-k", type=int, default=4)
    parser.add_argument("--split", choices=["all", "dev", "held_out"], default="all")
    parser.add_argument("--save-baseline", type=str, default="")
    parser.add_argument("--compare-baseline", type=str, default="")
    args = parser.parse_args()

    rep = run_evaluation(top_k=args.top_k, split=args.split)
    if args.save_baseline:
        with open(args.save_baseline, "w", encoding="utf-8") as bf:
            json.dump(rep, bf, indent=2)
        print(f"Saved baseline to {args.save_baseline}", flush=True)
    if args.compare_baseline and os.path.exists(args.compare_baseline):
        rep["regression_comparison"] = _compare_reports(rep, args.compare_baseline)

    print(json.dumps({k: v for k, v in rep.items() if k != "details"}, indent=2))
