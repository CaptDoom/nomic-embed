"""Database models for the offline email intelligence pipeline."""

from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, LargeBinary
from sqlalchemy.orm import declarative_base, relationship


Base = declarative_base()


class Email(Base):
    """Stable identity and searchable metadata for one source document."""

    __tablename__ = "emails"

    email_id = Column(Integer, primary_key=True)
    letter_no = Column(String, unique=True, index=True)
    subject = Column(String)
    sender = Column(String)
    receiver = Column(String)
    date = Column(String)
    deadline = Column(Text)
    document_hash = Column(String(64), nullable=False, unique=True, index=True)
    source_filename = Column(String)
    source_filepath = Column(String)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    body_record = relationship("EmailBody", back_populates="email", uselist=False, cascade="all, delete-orphan")
    attachments = relationship("Attachment", back_populates="email", cascade="all, delete-orphan")
    processing_logs = relationship("ProcessingLog", back_populates="email", cascade="all, delete-orphan")
    summaries = relationship("SummaryCache", back_populates="email", cascade="all, delete-orphan")


class EmailBody(Base):
    __tablename__ = "email_body"

    body_id = Column(Integer, primary_key=True)
    email_id = Column(Integer, ForeignKey("emails.email_id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    body = Column(Text, nullable=False)

    email = relationship("Email", back_populates="body_record")


class Relationship(Base):
    __tablename__ = "relationships"
    __table_args__ = (
        UniqueConstraint("source_email_id", "target_email_id", "relation", name="uq_relationship"),
        Index("ix_relationships_source", "source_email_id"),
        Index("ix_relationships_target", "target_email_id"),
    )

    relationship_id = Column(Integer, primary_key=True)
    source_email_id = Column(Integer, ForeignKey("emails.email_id", ondelete="CASCADE"), nullable=False)
    target_email_id = Column(Integer, ForeignKey("emails.email_id", ondelete="CASCADE"), nullable=False)
    relation = Column(String, nullable=False, default="REFERS_TO")


class Attachment(Base):
    __tablename__ = "attachments"

    attachment_id = Column(Integer, primary_key=True)
    email_id = Column(Integer, ForeignKey("emails.email_id", ondelete="CASCADE"), nullable=False, index=True)
    filename = Column(String, nullable=False)
    filepath = Column(String, nullable=False)

    email = relationship("Email", back_populates="attachments")


class ProcessingLog(Base):
    __tablename__ = "processing_logs"

    log_id = Column(Integer, primary_key=True)
    email_id = Column(Integer, ForeignKey("emails.email_id", ondelete="CASCADE"), index=True)
    stage = Column(String, nullable=False)
    status = Column(String, nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)

    email = relationship("Email", back_populates="processing_logs")


class MetadataAICache(Base):
    __tablename__ = "metadata_ai_cache"
    cache_key = Column(String(64), primary_key=True)
    result_json = Column(Text, nullable=False)


class SummaryCache(Base):
    __tablename__ = "summary_cache"
    __table_args__ = (UniqueConstraint("email_id", "model", name="uq_summary_cache_email_model"),)

    summary_id = Column(Integer, primary_key=True)
    email_id = Column(Integer, ForeignKey("emails.email_id", ondelete="CASCADE"), nullable=False, index=True)
    model = Column(String, nullable=False)
    summary = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    email = relationship("Email", back_populates="summaries")


class DakTriage(Base):
    """Branch, originator, recipient suggestion and reply draft for one letter."""

    __tablename__ = "dak_triage"

    email_id = Column(Integer, ForeignKey("emails.email_id", ondelete="CASCADE"), primary_key=True)
    branch = Column(String(1))
    suggested_branch = Column(String(1))
    confirmed_branch = Column(String(1))
    confidence = Column(String(10))
    reasons = Column(Text)
    received_from = Column(Text)
    addressed_to = Column(Text)
    suggested_user_id = Column(Integer, ForeignKey("users.user_id"))
    draft = Column(Text)
    draft_error = Column(Text)
    updated_at = Column(DateTime, default=datetime.utcnow)


class User(Base):
    """Authorised local application account."""

    __tablename__ = "users"

    user_id = Column(Integer, primary_key=True)
    office_key = Column(String(100), nullable=False, default="primary", server_default="primary")
    username = Column(String(50), nullable=False)
    username_key = Column(String(50), nullable=False, unique=True, index=True)
    password_hash = Column(String(255), nullable=False)
    security_question = Column(String(255), nullable=True)
    security_answer_hash = Column(String(255), nullable=True)
    display_name = Column(String(100), nullable=True)
    appointment = Column(String(100), nullable=True)
    section = Column(String(100), nullable=True)
    role = Column(String(30), nullable=False, default="USER")
    is_active = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class UserPhoto(Base):
    __tablename__ = "user_photos"
    user_id = Column(Integer, ForeignKey("users.user_id"), primary_key=True)
    image = Column(LargeBinary, nullable=False)


class LoginSession(Base):
    __tablename__ = "login_sessions"
    session_id = Column(String(64), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False, index=True)
    logged_in_at = Column(DateTime, nullable=False)
    last_seen_at = Column(DateTime, nullable=False)
    logged_out_at = Column(DateTime)


class MailboxDeletion(Base):
    """Per-user removal marker; never deletes shared documents or workflow data."""
    __tablename__ = "mailbox_deletions"
    user_id = Column(Integer, ForeignKey("users.user_id", ondelete="CASCADE"), primary_key=True)
    item_key = Column(String(80), primary_key=True)
    deleted_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class FileCase(Base):
    """Electronic movement record for an official receipt/file."""

    __tablename__ = "file_cases"

    case_id = Column(Integer, primary_key=True)
    receipt_no = Column(String(100), nullable=False, unique=True, index=True)
    email_id = Column(Integer, ForeignKey("emails.email_id", ondelete="SET NULL"), nullable=True)
    subject = Column(String(500), nullable=False)
    description = Column(Text, nullable=True)
    source_type = Column(String(30), nullable=False, default="Email")
    status = Column(String(30), nullable=False, default="RECEIVED", index=True)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    current_holder_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False, index=True)
    recommended_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    recommendation_reason = Column(Text, nullable=True)
    computer_no = Column(String(50), nullable=True, unique=True, index=True)
    file_no = Column(String(100), nullable=True, unique=True, index=True)
    primary_head = Column(String(150), nullable=True)
    secondary_head = Column(String(150), nullable=True)
    tertiary_head = Column(String(150), nullable=True)
    category = Column(String(50), nullable=True)
    lifecycle_state = Column(String(30), nullable=False, default="ACTIVE", index=True)
    closed_at = Column(DateTime, nullable=True)
    recycled_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class FileAction(Base):
    """Immutable movement and decision audit trail."""

    __tablename__ = "file_actions"

    action_id = Column(Integer, primary_key=True)
    case_id = Column(Integer, ForeignKey("file_cases.case_id", ondelete="CASCADE"), nullable=False, index=True)
    actor_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    from_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    to_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    action = Column(String(30), nullable=False)
    remarks = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)


class FileDraft(Base):
    """User-editable note, letter, approval or routine report."""

    __tablename__ = "file_drafts"

    draft_id = Column(Integer, primary_key=True)
    case_id = Column(Integer, ForeignKey("file_cases.case_id", ondelete="CASCADE"), nullable=False, index=True)
    author_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    draft_type = Column(String(30), nullable=False, default="Letter")
    content = Column(Text, nullable=False)
    status = Column(String(30), nullable=False, default="DRAFT")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class CaseReceipt(Base):
    """Attach multiple registered receipts/correspondences to one file."""

    __tablename__ = "case_receipts"
    __table_args__ = (
        UniqueConstraint("case_id", "email_id", name="uq_case_receipt"),
    )

    case_receipt_id = Column(Integer, primary_key=True)
    case_id = Column(Integer, ForeignKey("file_cases.case_id", ondelete="CASCADE"), nullable=False, index=True)
    email_id = Column(Integer, ForeignKey("emails.email_id", ondelete="CASCADE"), nullable=False, index=True)
    attached_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    page_no = Column(Integer, nullable=False)
    attached_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class FileNote(Base):
    """Numbered yellow working note or confirmed permanent green note."""

    __tablename__ = "file_notes"
    __table_args__ = (
        UniqueConstraint("case_id", "note_no", name="uq_case_note_no"),
    )

    note_id = Column(Integer, primary_key=True)
    case_id = Column(Integer, ForeignKey("file_cases.case_id", ondelete="CASCADE"), nullable=False, index=True)
    note_no = Column(Integer, nullable=False)
    author_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    content = Column(Text, nullable=False)
    colour = Column(String(10), nullable=False, default="YELLOW")
    is_confirmed = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    confirmed_at = Column(DateTime, nullable=True)


class DispatchRecord(Base):
    """Dispatch register entry for an approved outward communication."""

    __tablename__ = "dispatch_records"

    dispatch_id = Column(Integer, primary_key=True)
    case_id = Column(Integer, ForeignKey("file_cases.case_id", ondelete="CASCADE"), nullable=False, index=True)
    draft_id = Column(Integer, ForeignKey("file_drafts.draft_id", ondelete="SET NULL"), nullable=True)
    dispatched_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    dispatch_no = Column(String(100), nullable=False, unique=True, index=True)
    mode = Column(String(30), nullable=False)
    addressee = Column(Text, nullable=False)
    copy_to = Column(Text, nullable=True)
    dispatched_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class Acknowledgement(Base):
    """Acknowledgement requested or received for a receipt/dispatch."""

    __tablename__ = "acknowledgements"

    acknowledgement_id = Column(Integer, primary_key=True)
    case_id = Column(Integer, ForeignKey("file_cases.case_id", ondelete="CASCADE"), nullable=False, index=True)
    dispatch_id = Column(Integer, ForeignKey("dispatch_records.dispatch_id", ondelete="CASCADE"), nullable=True)
    status = Column(String(30), nullable=False, default="REQUESTED")
    details = Column(Text, nullable=True)
    recorded_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    recorded_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class DigitalSignature(Base):
    """Auditable local signature declaration; not a certificate-based PKI signature."""

    __tablename__ = "digital_signatures"

    signature_id = Column(Integer, primary_key=True)
    case_id = Column(Integer, ForeignKey("file_cases.case_id", ondelete="CASCADE"), nullable=False, index=True)
    draft_id = Column(Integer, ForeignKey("file_drafts.draft_id", ondelete="CASCADE"), nullable=True)
    signer_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    signer_name = Column(String(100), nullable=False)
    signer_appointment = Column(String(100), nullable=True)
    content_digest = Column(String(64), nullable=False)
    signed_at = Column(DateTime, default=datetime.utcnow, nullable=False)
