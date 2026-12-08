"""Claim-to-evidence grounding validation with equivalence normalization."""
from __future__ import annotations

import re
from dataclasses import dataclass, field


_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}

_DATE_RE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}"
    r"|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2},?\s+\d{4}"
    r"|\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{4})\b",
    re.IGNORECASE,
)
_CURRENCY_RE = re.compile(
    r"(?:[$€£¥₹]\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:million|billion|k|m|b))?"
    r"|(?:usd|eur|gbp|inr)\s+\d[\d,]*(?:\.\d+)?(?:\s?(?:million|billion|k|m|b))?"
    r"|\b\d[\d,]*(?:\.\d+)?\s?(?:usd|eur|gbp|inr)\b)",
    re.IGNORECASE,
)
_ENTITY_RE = re.compile(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3})\b")
_BULLET_NUM_RE = re.compile(r"(?m)^\s*\d+[.)]\s+")


def normalize_number_words(text: str) -> str:
    """Convert common English number words (e.g. 'forty-five') into digits for comparison."""
    lower = text.lower()

    def replace_compound(m: re.Match) -> str:
        t_word = m.group(1)
        u_word = m.group(2)
        return str(_TENS[t_word] + _UNITS[u_word])

    tens_pat = "|".join(_TENS.keys())
    units_pat = "|".join(k for k in _UNITS.keys() if _UNITS[k] < 10 and _UNITS[k] > 0)
    lower = re.sub(rf"\b({tens_pat})[-\s]+({units_pat})\b", replace_compound, lower)

    for word, val in {**_UNITS, **_TENS}.items():
        lower = re.sub(rf"\b{word}\b", str(val), lower)
    return lower


def _normalize_currency_token(val: str) -> str:
    s = val.lower().replace(",", "").replace(" ", "")
    s = s.replace("$", "usd").replace("€", "eur").replace("£", "gbp").replace("₹", "inr")
    # Put digits first for canonical comparison: usd120000 vs 120000usd
    m = re.match(r"^([a-z]+)(\d+(?:\.\d+)?)(.*)$", s)
    if m:
        return f"{m.group(2)}{m.group(1)}{m.group(3)}"
    return s


def _extract_numbers(text: str) -> set[str]:
    cleaned = _BULLET_NUM_RE.sub("", text)
    norm = normalize_number_words(cleaned)
    nums = set()
    for m in re.findall(r"\b\d[\d,]*(?:\.\d+)?%?\b", norm):
        nums.add(m.replace(",", ""))
    return nums


@dataclass
class GroundingReport:
    grounded: bool
    unsupported_numbers: list[str] = field(default_factory=list)
    unsupported_dates: list[str] = field(default_factory=list)
    unsupported_currencies: list[str] = field(default_factory=list)
    unsupported_entities: list[str] = field(default_factory=list)

    @property
    def all_unsupported(self) -> list[str]:
        return (
            self.unsupported_currencies
            + self.unsupported_dates
            + self.unsupported_numbers
            + self.unsupported_entities
        )


def validate_grounding(answer: str, evidence_text: str) -> GroundingReport:
    """Validate numbers, dates, currency, and multi-word entities in answer against evidence."""
    if not answer.strip() or not evidence_text.strip():
        return GroundingReport(grounded=True)

    ev_norm_nums = _extract_numbers(evidence_text)
    ans_nums = _extract_numbers(answer)
    # Ignore small citation page numbers like Page 1, 2, 3 if preceded by 'page' or 'slide'
    page_refs = set(
        re.findall(r"(?:page|slide|section|chunk)\s+(\d+)", answer, flags=re.IGNORECASE)
    )
    unsupported_nums = sorted(
        n for n in (ans_nums - ev_norm_nums) if n not in page_refs
    )

    ev_dates = {re.sub(r"[,\s]+", " ", d.lower()).strip() for d in _DATE_RE.findall(evidence_text)}
    ans_dates = [d for d in _DATE_RE.findall(answer)]
    unsupported_dates = [
        d for d in ans_dates
        if re.sub(r"[,\s]+", " ", d.lower()).strip() not in ev_dates
    ]

    ev_curr = {_normalize_currency_token(c) for c in _CURRENCY_RE.findall(evidence_text)}
    ans_curr = _CURRENCY_RE.findall(answer)
    unsupported_curr = [
        c for c in ans_curr if _normalize_currency_token(c) not in ev_curr
    ]

    ev_lower = evidence_text.lower()
    ans_entities = _ENTITY_RE.findall(answer)
    ans_acronyms = re.findall(r"\b[A-Z]{2,8}\b", answer)
    unsupported_ents = []
    for ent in dict.fromkeys(ans_entities + ans_acronyms):
        if ent.lower() not in ev_lower:
            # Skip generic markdown/heading phrases or currency codes handled separately
            if ent.lower() in {
                "key points", "executive summary", "sufficient supporting",
                "usd", "eur", "gbp", "inr", "ai", "rag",
            }:
                continue
            unsupported_ents.append(ent)

    # Remove numbers that are already captured inside currency or date strings
    curr_digits = {re.sub(r"[^\d.]", "", c) for c in unsupported_curr}
    unsupported_nums = [n for n in unsupported_nums if n not in curr_digits]

    grounded = not (unsupported_nums or unsupported_dates or unsupported_curr or unsupported_ents)
    return GroundingReport(
        grounded=grounded,
        unsupported_numbers=unsupported_nums[:6],
        unsupported_dates=unsupported_dates[:6],
        unsupported_currencies=unsupported_curr[:6],
        unsupported_entities=unsupported_ents[:6],
    )
