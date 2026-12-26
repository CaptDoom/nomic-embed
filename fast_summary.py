"""Deterministic extractive summaries: stored text only, no OCR or model calls."""
import hashlib
import json
import re
from collections import Counter

from sqlalchemy.dialects.sqlite import insert
from database import get_session
from models import Email, EmailBody, SummaryCache

VERSION = "extractive-v1"
UNKNOWN = "Not identified—check the original."
ACTION = re.compile(r"\b(submit|forward|provide|requested|required|ensure|directed|shall|must|please|attend|report)\b", re.I)
DEADLINE = re.compile(r"\b(deadline|not later than|no later than|on or before|by\s+\d+|before\s+\d+|due date|within\s+\d+)\b", re.I)
DATE = re.compile(r"\b\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}\b|\b\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\b", re.I)


def extract_summary(body, subject="", letter_no="", date=""):
    if not (body or "").strip():
        return "No readable text is available. Check the original document or OCR result."
    lines = [re.sub(r"\s+", " ", line).strip() for line in body.splitlines()]
    counts = Counter(line.casefold() for line in lines if line)
    seen = set()
    sentences = []
    for line in lines:
        # Remove standalone page counters, not dates or substantive numeric lines.
        if not line or re.fullmatch(r"page\s+\d+(?:\s+of\s+\d+)?", line, re.I):
            continue
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", line):
            key = sentence.casefold()
            if key in seen or len(sentence.split()) < 4:
                continue
            seen.add(key)
            sentences.append(sentence)
    terms = {word for word in re.findall(r"\w+", subject.casefold()) if len(word) > 3}
    def score(sentence):
        words = set(re.findall(r"\w+", sentence.casefold()))
        repeated_header = counts[sentence.casefold()] > 1 and not ACTION.search(sentence)
        return (len(terms & words) * 2 + bool(ACTION.search(sentence)) * 5
                + bool(DEADLINE.search(sentence)) * 5 + bool(DATE.search(sentence)) * 2
                + bool(re.search(r"\b(ref|reference|rs|inr|amount)\b", sentence, re.I))
                - 3 * repeated_header)
    ranked = sorted(range(len(sentences)), key=lambda i: (-score(sentences[i]), i))[:5]
    points = [sentences[i] for i in sorted(ranked)]
    actions = [s for s in sentences if ACTION.search(s)][:3]
    deadlines = [s for s in sentences if DEADLINE.search(s)][:3]
    def section(title, values):
        return title + "\n" + ("\n".join("• " + value for value in values) if values else UNKNOWN)
    return "\n\n".join([
        f"Subject: {subject or 'Not identified'}\nLetter: {letter_no or 'Not identified'}\nDate: {date or 'Not identified'}",
        section("Important points (original wording)", points),
        section("Possible required actions (verify)", actions),
        section("Possible deadlines (verify)", deadlines),
        "Extractive summary—not an interpretation. OCR errors and missing context can affect this result. Check the original before acting.",
    ])


def summarise_letter(email_id):
    with get_session() as db:
        letter = db.get(Email, email_id)
        body = db.query(EmailBody).filter_by(email_id=email_id).first()
        if letter is None:
            raise ValueError("The selected letter was not found.")
        data = dict(body=body.body if body else "", subject=letter.subject or "",
                    letter_no=letter.letter_no or "", date=letter.date or "")
        fingerprint = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        key = VERSION + ":" + fingerprint
        cached = db.query(SummaryCache).filter_by(email_id=email_id, model=key).first()
        if cached:
            return cached.summary
        summary = extract_summary(**data)
        db.execute(insert(SummaryCache).values(email_id=email_id, model=key, summary=summary)
                   .on_conflict_do_nothing(index_elements=["email_id", "model"]))
        db.commit()
        return summary
