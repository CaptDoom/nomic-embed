"""SQLite persistence helpers for email ingestion."""

import hashlib
import os
import re
import sqlite3
from datetime import datetime
from collections import deque
from contextlib import closing
from pathlib import Path

from sqlalchemy import create_engine, event, func, or_
from sqlalchemy.orm import sessionmaker

from models import Base, Email, EmailBody, ProcessingLog, Relationship

PROJECT_DIR = Path(__file__).resolve().parent
DATABASE_PATH = PROJECT_DIR / "database" / "emails.db"
DATABASE_URL = f"sqlite:///{DATABASE_PATH.as_posix()}"

engine = create_engine(DATABASE_URL)


@event.listens_for(engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
    dbapi_connection.execute("PRAGMA foreign_keys=ON")


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def letter_number_key(value):
    """Return a formatting-insensitive key for an official letter number."""
    return re.sub(r"[^a-z0-9]", "", (value or "").casefold())


def create_database():
    """Create all tables and indexes if they do not already exist."""
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    # Back up an existing account database once before the additive presence migration.
    if DATABASE_PATH.exists():
        with closing(sqlite3.connect(str(DATABASE_PATH))) as source:
            existing = {row[1] for row in source.execute("PRAGMA table_info(users)")}
            email_columns = {row[1] for row in source.execute("PRAGMA table_info(emails)")}
            triage_columns = {row[1] for row in source.execute("PRAGMA table_info(dak_triage)")}
            if existing and (
                "office_key" not in existing
                or "deadline" not in email_columns
                or (triage_columns and not {"suggested_branch", "confirmed_branch"} <= triage_columns)
            ):
                backup_dir = DATABASE_PATH.parent / "backups"
                backup_dir.mkdir(exist_ok=True)
                backup_path = backup_dir / ("before_presence_" + datetime.utcnow().strftime("%Y%m%d_%H%M%S_%f") + ".db")
                with closing(sqlite3.connect(str(backup_path))) as backup:
                    source.backup(backup)
    Base.metadata.create_all(bind=engine)
    # Existing databases created before original-file download support need a
    # small SQLite migration. New databases receive these fields from models.py.
    with engine.begin() as connection:
        columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(emails)")}
        if "source_filename" not in columns:
            connection.exec_driver_sql("ALTER TABLE emails ADD COLUMN source_filename TEXT")
        if "source_filepath" not in columns:
            connection.exec_driver_sql("ALTER TABLE emails ADD COLUMN source_filepath TEXT")
        if "deadline" not in columns:
            connection.exec_driver_sql("ALTER TABLE emails ADD COLUMN deadline TEXT")
        user_columns = {
            row[1]
            for row in connection.exec_driver_sql("PRAGMA table_info(users)")
        }
        if "security_question" not in user_columns:
            connection.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN security_question TEXT"
            )
        if "security_answer_hash" not in user_columns:
            connection.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN security_answer_hash TEXT"
            )
        for column_name, column_type in (
            ("office_key", "TEXT NOT NULL DEFAULT 'primary'"),
            ("display_name", "TEXT"),
            ("appointment", "TEXT"),
            ("section", "TEXT"),
            ("role", "TEXT NOT NULL DEFAULT 'USER'"),
        ):
            if column_name not in user_columns:
                connection.exec_driver_sql(
                    f"ALTER TABLE users ADD COLUMN {column_name} {column_type}"
                )
        case_columns = {
            row[1]
            for row in connection.exec_driver_sql("PRAGMA table_info(file_cases)")
        }
        for column_name, column_type in (
            ("computer_no", "TEXT"),
            ("file_no", "TEXT"),
            ("primary_head", "TEXT"),
            ("secondary_head", "TEXT"),
            ("tertiary_head", "TEXT"),
            ("category", "TEXT"),
            ("lifecycle_state", "TEXT NOT NULL DEFAULT 'ACTIVE'"),
            ("closed_at", "DATETIME"),
            ("recycled_at", "DATETIME"),
        ):
            if column_name not in case_columns:
                connection.exec_driver_sql(
                    f"ALTER TABLE file_cases ADD COLUMN {column_name} {column_type}"
                )
        connection.exec_driver_sql(
            "UPDATE file_cases SET computer_no = 'COMP-' || printf('%06d', case_id) "
            "WHERE computer_no IS NULL"
        )
        connection.exec_driver_sql(
            "UPDATE file_cases SET file_no = 'FILE-' || printf('%06d', case_id) "
            "WHERE file_no IS NULL"
        )
        connection.exec_driver_sql(
            "UPDATE users SET role = 'ADMIN' WHERE user_id = "
            "(SELECT MIN(user_id) FROM users) "
            "AND NOT EXISTS (SELECT 1 FROM users WHERE role = 'ADMIN')"
        )
        connection.exec_driver_sql(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_file_cases_computer_no "
            "ON file_cases(computer_no)"
        )
        connection.exec_driver_sql(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_file_cases_file_no "
            "ON file_cases(file_no)"
        )
        triage_columns = {
            row[1]
            for row in connection.exec_driver_sql("PRAGMA table_info(dak_triage)")
        }
        if "suggested_branch" not in triage_columns:
            connection.exec_driver_sql(
                "ALTER TABLE dak_triage ADD COLUMN suggested_branch VARCHAR(1)"
            )
            connection.exec_driver_sql(
                "UPDATE dak_triage SET suggested_branch = branch "
                "WHERE suggested_branch IS NULL"
            )
        if "confirmed_branch" not in triage_columns:
            connection.exec_driver_sql(
                "ALTER TABLE dak_triage ADD COLUMN confirmed_branch VARCHAR(1)"
            )
        from search_index import ensure_search_index
        ensure_search_index(connection)
    print("Database created successfully!")


def get_session():
    return SessionLocal()


def document_hash(file_path):
    """Return the SHA-256 digest of a document without loading it all at once."""
    digest = hashlib.sha256()
    with open(file_path, "rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def email_exists(document_digest):
    session = get_session()
    try:
        return session.query(Email.email_id).filter(Email.document_hash == document_digest).first() is not None
    finally:
        session.close()


def save_email(metadata, file_path):
    """Persist metadata and body atomically, deduplicating by document content."""
    digest = document_hash(file_path)
    session = get_session()
    try:
        existing = session.query(Email).filter(Email.document_hash == digest).first()
        if existing:
            # Reprocessing refreshes metadata so parser improvements also apply
            # to documents that were indexed by an older application version.
            existing.subject = metadata.get("subject")
            existing.letter_no = metadata.get("letter_no")
            existing.sender = metadata.get("sender")
            existing.receiver = metadata.get("receiver")
            existing.date = metadata.get("date")
            existing.deadline = metadata.get("deadline")
            existing.source_filename = os.path.basename(file_path)
            existing.source_filepath = os.path.abspath(file_path)
            body = session.query(EmailBody).filter(EmailBody.email_id == existing.email_id).first()
            if body:
                body.body = metadata.get("body") or ""
            else:
                session.add(EmailBody(email_id=existing.email_id, body=metadata.get("body") or ""))
            session.add(ProcessingLog(
                email_id=existing.email_id,
                stage="Metadata Extraction",
                status="Refreshed",
            ))
            session.commit()
            print(f"Refreshed existing document: {os.path.basename(file_path)}")
            return existing.email_id

        email = Email(
            subject=metadata.get("subject"),
            letter_no=metadata.get("letter_no"),
            sender=metadata.get("sender"),
            receiver=metadata.get("receiver"),
            date=metadata.get("date"),
            deadline=metadata.get("deadline"),
            document_hash=digest,
            source_filename=os.path.basename(file_path),
            source_filepath=os.path.abspath(file_path),
        )
        session.add(email)
        session.flush()
        session.add(EmailBody(email_id=email.email_id, body=metadata.get("body") or ""))
        session.add(ProcessingLog(email_id=email.email_id, stage="Metadata Extraction", status="Success"))
        session.commit()
        print(f"Email {email.letter_no or email.email_id} saved successfully!")
        return email.email_id
    except Exception as error:
        session.rollback()
        print("Error:", error)
        return None
    finally:
        session.close()


def create_reference_relationships(reference_pairs):
    """Create ID-based REFERS_TO edges after every document in a batch is saved.

    ``reference_pairs`` contains (source_email_id, referenced_letter_no) tuples;
    letter numbers are used only for this one-time lookup and never stored in
    the relationships table.
    """
    session = get_session()
    try:
        created = 0
        source_ids = {source_id for source_id, _ in reference_pairs}
        if not source_ids:
            return 0
        # Include both committed relationships and relationships added earlier
        # in this batch. Session autoflush is disabled, so repeated SELECTs do
        # not otherwise see pending INSERT objects.
        known_relationships = {
            (source_id, target_id, relation)
            for source_id, target_id, relation in session.query(
                Relationship.source_email_id,
                Relationship.target_email_id,
                Relationship.relation,
            ).filter(Relationship.source_email_id.in_(source_ids))
        }
        emails_by_key = {
            letter_number_key(letter_no): email_id
            for email_id, letter_no in session.query(Email.email_id, Email.letter_no)
            if letter_number_key(letter_no)
        }
        for source_email_id, referenced_letter_no in reference_pairs:
            target_id = emails_by_key.get(letter_number_key(referenced_letter_no))
            if not target_id or target_id == source_email_id:
                continue
            relationship_key = (source_email_id, target_id, "REFERS_TO")
            if relationship_key in known_relationships:
                continue
            session.add(Relationship(
                source_email_id=source_email_id,
                target_email_id=target_id,
                relation="REFERS_TO",
            ))
            known_relationships.add(relationship_key)
            created += 1
        session.commit()
        return created
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def log_processing_stage(email_ids, stage, status):
    """Record a completed processing stage for one or more stored emails."""
    session = get_session()
    try:
        session.add_all(
            ProcessingLog(email_id=email_id, stage=stage, status=status)
            for email_id in email_ids
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def find_saved_uploads(file_paths):
    """Resolve already saved upload paths without repeating extraction."""
    paths = [str(Path(path).resolve()) for path in file_paths]
    with get_session() as session:
        return [{"email_id": row.email_id, "filename": row.source_filename}
                for row in session.query(Email).filter(Email.source_filepath.in_(paths)).all()]


def list_emails():
    """Return metadata for the email explorer, newest records first."""
    session = get_session()
    try:
        emails = session.query(Email).order_by(Email.created_at.desc()).all()
        return [
            {
                "email_id": email.email_id,
                "letter_no": email.letter_no or "Unknown",
                "subject": email.subject or "",
                "sender": email.sender or "",
                "receiver": email.receiver or "",
                "date": email.date or "",
                "created_at": email.created_at.strftime("%d %b %Y %H:%M"),
            }
            for email in emails
        ]
    finally:
        session.close()


def get_email_details(email_id):
    """Return one email, its full body, related letters, and processing logs."""
    session = get_session()
    try:
        email = session.query(Email).filter(Email.email_id == email_id).first()
        if not email:
            return None

        body = session.query(EmailBody).filter(EmailBody.email_id == email_id).first()
        links = session.query(Relationship).filter(
            (Relationship.source_email_id == email_id) | (Relationship.target_email_id == email_id)
        ).all()
        other_ids = {
            link.target_email_id if link.source_email_id == email_id else link.source_email_id
            for link in links
        }
        emails_by_id = (
            {item.email_id: item for item in session.query(Email).filter(Email.email_id.in_(other_ids))}
            if other_ids else {}
        )
        related = []
        for link in links:
            is_source = link.source_email_id == email_id
            other = emails_by_id.get(link.target_email_id if is_source else link.source_email_id)
            if not other:
                continue
            related.append({
                "direction": "Refers to" if is_source else "Referred by",
                "letter_no": other.letter_no or "Unknown",
                "subject": other.subject or "",
                "relation": link.relation,
            })

        logs = [
            {
                "stage": log.stage,
                "status": log.status,
                "timestamp": log.timestamp.strftime("%d %b %Y %H:%M"),
            }
            for log in (
                session.query(ProcessingLog)
                .filter(ProcessingLog.email_id == email_id)
                .order_by(ProcessingLog.timestamp.desc())
            )
        ]
        return {
            "email_id": email.email_id,
            "letter_no": email.letter_no or "Unknown",
            "subject": email.subject or "",
            "sender": email.sender or "",
            "receiver": email.receiver or "",
            "date": email.date or "",
            "body": body.body if body else "",
            "deadline": email.deadline or "",
            "source_filename": email.source_filename or "",
            "source_filepath": email.source_filepath or "",
            "related": related,
            "logs": logs,
        }
    finally:
        session.close()


def list_email_reference_texts(letter_nos=None):
    """Return stored bodies needed for the lightweight relationship refresh.

    When letter_nos is given, only bodies that can mention one of those new
    letter numbers are returned. None keeps the full scan for compatibility.
    """
    session = get_session()
    try:
        query = session.query(Email, EmailBody).join(
            EmailBody, Email.email_id == EmailBody.email_id
        )
        if letter_nos is not None:
            patterns = []
            for letter_no in letter_nos:
                tokens = [token for token in re.split(r"[^a-z0-9]+", (letter_no or "").casefold()) if token]
                if tokens:
                    patterns.append("%" + "%".join(tokens) + "%")
            if not patterns:
                return []
            query = query.filter(or_(*(func.lower(EmailBody.body).like(pattern) for pattern in patterns)))
        records = query.all()
        return [
            {
                "email_id": email.email_id,
                "letter_no": email.letter_no,
                "body": body.body,
            }
            for email, body in records
        ]
    finally:
        session.close()


def find_email_by_letter_no(letter_no):
    """Find an email by its official letter number, ignoring letter case."""
    normalized = letter_number_key(letter_no)
    if not normalized:
        return None

    session = get_session()
    try:
        email_id = next(
            (item_id for item_id, letter_no in session.query(Email.email_id, Email.letter_no)
             if letter_number_key(letter_no) == normalized),
            None,
        )
        return get_email_details(email_id) if email_id else None
    finally:
        session.close()


def search_emails_by_subject(subject_query, limit=50):
    """Return letters whose subjects contain all supplied words."""
    words = [word for word in re.split(r"\s+", (subject_query or "").strip()) if word]
    if not words:
        return []

    session = get_session()
    try:
        query = session.query(Email)
        for word in words:
            query = query.filter(Email.subject.ilike(f"%{word}%"))
        emails = query.order_by(Email.created_at.desc()).limit(limit).all()
        return [
            {
                "email_id": email.email_id,
                "letter_no": email.letter_no or "Unknown",
                "subject": email.subject or "No subject",
                "date": email.date or "Unknown",
                "source_filename": email.source_filename or "",
            }
            for email in emails
        ]
    finally:
        session.close()


def get_original_file_by_letter_no(letter_no):
    """Return the original uploaded document path and name for one letter."""
    normalized = letter_number_key(letter_no)
    if not normalized:
        return None

    session = get_session()
    try:
        email = next(
            (item for item in session.query(Email).all() if letter_number_key(item.letter_no) == normalized),
            None,
        )
        if not email or not email.source_filepath:
            return None
        if not os.path.isfile(email.source_filepath):
            return None
        return {
            "filename": email.source_filename or os.path.basename(email.source_filepath),
            "filepath": email.source_filepath,
            "letter_no": email.letter_no,
            "date": email.date,
        }
    finally:
        session.close()


def get_reference_chain_by_letter_no(letter_no):
    """Return every letter connected through REFERS_TO links, starting at the match."""
    normalized = letter_number_key(letter_no)
    if not normalized:
        return []

    session = get_session()
    try:
        start = next(
            (item for item in session.query(Email).all() if letter_number_key(item.letter_no) == normalized),
            None,
        )
        if not start:
            return []

        links = session.query(Relationship).filter(Relationship.relation == "REFERS_TO").all()
        neighbours = {}
        for link in links:
            neighbours.setdefault(link.source_email_id, []).append(link.target_email_id)
            neighbours.setdefault(link.target_email_id, []).append(link.source_email_id)

        ordered_ids = []
        queue = deque([start.email_id])
        seen = set()
        while queue:
            current_id = queue.popleft()
            if current_id in seen:
                continue
            seen.add(current_id)
            ordered_ids.append(current_id)
            queue.extend(neighbours.get(current_id, []))
    finally:
        session.close()

    return [get_email_details(email_id) for email_id in ordered_ids]
