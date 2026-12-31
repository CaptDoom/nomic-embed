"""Inward letter triage: originator, A/G/Q branch, recipient and reply draft.

Rules decide the branch so every result is explainable and works without Ollama.
Ollama is used only for the reply draft. Nothing is sent without a user click.
"""
import json
import re
from datetime import datetime
from pathlib import Path

from access import require_active_user
from database import get_email_details, get_session
from draft_guard import clean_sender
from models import DakTriage, Email, FileAction, FileDraft
from workflow import _route_in_session, list_active_users

RULES_PATH = Path(__file__).with_name("branch_rules.json")
NOT_IDENTIFIED = "Not identified - check the letter"
NOISE = re.compile(r"^(?:tele|tel|fax|e-?mail|through|secret|confidential|restricted|unclassified|by\s+(?:hand|post|sds))\b", re.I)
# Account section/appointment tokens that mark which branch an account serves.
ACCOUNT_TOKENS = {
    "A": {"a", "aq", "adm", "adjt", "adjutant", "aag", "daag", "pers"},
    "G": {"g", "gs", "gso1", "gso2", "gso3", "ops", "trg", "int"},
    "Q": {"q", "aq", "qm", "aqmg", "daqmg", "log"},
}


def load_rules():
    return json.loads(RULES_PATH.read_text(encoding="utf-8"))


def _hits(keywords, text):
    return [w for w in keywords if re.search(rf"\b{re.escape(w)}s?\b", text, re.I)]


def classify_branch(letter_no, subject, body):
    """Return (branch or None, confidence, reasons). None means a person decides."""
    scores, reasons = {}, {}
    parts = {p.strip().upper() for p in re.split(r"[/\\]", letter_no or "")}
    for code, rule in load_rules().items():
        in_subject = _hits(rule["keywords"], subject or "")
        in_body = [w for w in _hits(rule["keywords"], body or "") if w not in in_subject]
        score = 3 * len(in_subject) + min(len(in_body), 4)
        why = []
        if in_subject:
            why.append("subject: " + ", ".join(in_subject))
        if in_body:
            why.append("body: " + ", ".join(in_body[:4]))
        if any(re.fullmatch(rf"N?{code}\d?", part) for part in parts):
            score += 4
            why.append(f"letter number carries /{code}")
        scores[code], reasons[code] = score, why
    ranked = sorted(scores, key=scores.get, reverse=True)
    best, second = scores[ranked[0]], scores[ranked[1]]
    if best < 3 or best - second < 2:
        close = [f"{c}={scores[c]}" for c in ranked]
        return None, "Review", ["No clear winner (" + ", ".join(close) + ")"]
    return ranked[0], "High" if best - second >= 4 else "Medium", reasons[ranked[0]]


def filename_title(filename):
    """Words from a file name, splitting out known terms from run-together text."""
    title = re.sub(r"[_\-\[\]().\d]+", " ", filename.rsplit(".", 1)[0])
    terms = {w for rule in load_rules().values() for w in rule["keywords"] if len(w) >= 4}
    pattern = "|".join(sorted(map(re.escape, terms), key=len, reverse=True))
    return re.sub(rf"({pattern})s?", r" \g<0> ", title, flags=re.I)


def originator(sender):
    """Clean the originator block the parser found above the letter number."""
    parts = [p.strip() for p in clean_sender(sender).split(",")]
    parts = [p for p in parts if p and not NOISE.match(p)]
    parts = [re.sub(r"^from\s*[:\-]\s*", "", p, flags=re.I) for p in parts]
    return ", ".join(parts) or NOT_IDENTIFIED


def suggest_recipient(branch, users):
    """Return the one account serving this branch, preferring the section field."""
    if not branch:
        return None
    for field in ("section", "appointment"):
        matches = [u for u in users
                   if ACCOUNT_TOKENS[branch] & set(re.findall(r"[a-z0-9]+", (u.get(field) or "").casefold()))]
        if matches:
            # Several holders: leave the choice to the user.
            return matches[0] if len(matches) == 1 else None
    return None


def get_triage(email_id):
    with get_session() as db:
        row = db.get(DakTriage, email_id)
        if not row:
            return None
        return {c.name: getattr(row, c.name) for c in DakTriage.__table__.columns}


def triage_email(email_id, actor_user_id, draft=True, redraft=False):
    """Classify one stored letter and, by default, prepare its reply draft."""
    with get_session() as db:
        require_active_user(db, actor_user_id)
    details = get_email_details(email_id)
    if not details:
        raise ValueError("The letter could not be found.")
    letter_no = None if details["letter_no"] == "Unknown" else details["letter_no"]
    # With no subject, the file name is the next best description of the letter.
    title = details["subject"] or filename_title(details["source_filename"])
    branch, confidence, reasons = classify_branch(letter_no, title, details["body"])
    user = suggest_recipient(branch, list_active_users(exclude_user_id=actor_user_id))
    old = get_triage(email_id) or {}
    text, error = old.get("draft"), old.get("draft_error")
    if draft and (redraft or not text):
        error = None
        try:
            from ask import generate_reply_report
            text, source = generate_reply_report(email_id, actor_user_id=actor_user_id)
            if source.get("draft_warnings"):
                error = "Removed unverified text: " + " | ".join(source["draft_warnings"])
        except RuntimeError as exc:
            text, error = None, f"Draft not created: {exc}"
    with get_session() as db:
        row = db.get(DakTriage, email_id) or DakTriage(email_id=email_id)
        row.branch, row.suggested_branch = branch, branch
        row.confidence, row.reasons = confidence, "; ".join(reasons)
        row.received_from = originator(details["sender"])
        row.addressed_to = details["receiver"] or NOT_IDENTIFIED
        row.suggested_user_id = user["user_id"] if user else None
        row.draft, row.draft_error, row.updated_at = text, error, datetime.utcnow()
        db.add(row)
        db.commit()
    return get_triage(email_id)


def correct_fields(email_id, sender, letter_no, date, subject, actor_user_id=None):
    """Save the values a person read off the original letter."""
    values = {"sender": sender, "letter_no": letter_no, "date": date, "subject": subject}
    with get_session() as db:
        if actor_user_id is not None:
            require_active_user(db, actor_user_id)
        email = db.get(Email, email_id)
        number = letter_no.strip()
        if number and db.query(Email).filter(Email.letter_no == number, Email.email_id != email_id).first():
            raise ValueError(f"Another letter already has the number {number}.")
        for name, value in values.items():
            setattr(email, name, value.strip() or None)
        db.commit()


def confirm_and_send(email_id, actor_user_id, recipient_user_id, branch, draft_text):
    """Atomically mark a letter to chosen accounts and attach the reviewed draft.

    recipient_user_id may be one account id or a list of ids. Files, drafts,
    triage confirmation and audit actions are committed together or not at all.
    """
    if branch not in load_rules():
        raise ValueError("Choose branch A, G or Q before sending.")
    raw = recipient_user_id if isinstance(recipient_user_id, (list, tuple, set)) else [recipient_user_id]
    recipients = list(dict.fromkeys(int(r) for r in raw if r not in (None, "")))
    if not recipients:
        raise ValueError("Choose at least one account to mark the letter to.")
    if actor_user_id in recipients:
        raise ValueError("Select accounts other than your own account.")
    case_ids = []
    with get_session() as db:
        try:
            db.connection().exec_driver_sql("BEGIN IMMEDIATE")
            require_active_user(db, actor_user_id)
            for recipient in recipients:
                case_ids.append(_route_in_session(db, email_id, actor_user_id, recipient))
            row = db.get(DakTriage, email_id) or DakTriage(email_id=email_id)
            if row.branch and not row.suggested_branch:
                row.suggested_branch = row.branch
            row.confirmed_branch = branch
            if draft_text is not None:
                row.draft = draft_text
            db.add(row)
            if (draft_text or "").strip():
                for case_id in case_ids:
                    db.add(FileDraft(case_id=case_id, author_user_id=actor_user_id,
                                     draft_type="Letter", content=draft_text.strip()))
            for case_id in case_ids:
                db.add(FileAction(case_id=case_id, actor_user_id=actor_user_id,
                                  action="TRIAGE", remarks=f"Confirmed {branch} Branch."))
            db.commit()
        except Exception:
            db.rollback()
            raise
    return case_ids
