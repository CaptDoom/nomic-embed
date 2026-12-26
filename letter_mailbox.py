"""Simple letter mailbox with per-user removal, preserving shared documents."""
from sqlalchemy.dialects.sqlite import insert
from database import get_session
from models import Email, FileCase, FileAction, User, MailboxDeletion
from presence import heartbeat


def mailbox_lists(user_id):
    with get_session() as db:
        user = db.get(User, user_id)
        if not user or not user.is_active:
            raise PermissionError("An active account is required.")
        # This installation has one confirmed shared office. Email records have
        # no ownership column yet; do not expose that shared list across offices.
        offices = {row[0] for row in db.query(User.office_key).distinct()}
        if len(offices) != 1:
            raise PermissionError("Office ownership must be configured before sharing the saved-letter mailbox across offices.")
        users = {u.user_id: u.display_name or u.username for u in db.query(User).all()}
        cases = {c.case_id: c for c in db.query(FileCase).filter(FileCase.lifecycle_state != "RECYCLED")}
        emails = {e.email_id: e for e in db.query(Email).all()}
        saved = {}
        for email in emails.values():
            saved[f"letter:{email.email_id}"] = dict(
                key=f"letter:{email.email_id}", email_id=email.email_id, case_id=None,
                letter_no=email.letter_no or "Unknown", subject=email.subject or "No subject",
                date=email.date or "", saved_at=email.created_at.strftime("%d %b %Y %H:%M"),
            )
        inbox, sent = {}, {}
        actions = db.query(FileAction).filter(FileAction.action.in_(["CREATE", "FORWARD", "RETURN"])).order_by(FileAction.action_id).all()
        for action in actions:
            case = cases.get(action.case_id)
            if case is None or not action.to_user_id or action.to_user_id == action.actor_user_id:
                continue
            incoming = action.to_user_id == user_id
            outgoing = action.actor_user_id == user_id
            if not incoming and not outgoing:
                continue
            key = f"letter:{case.email_id}" if case.email_id in emails else f"case:{case.case_id}"
            base = saved.get(key) or dict(key=key, email_id=None, case_id=case.case_id,
                letter_no=case.receipt_no, subject=case.subject, date="",
                saved_at=case.created_at.strftime("%d %b %Y %H:%M"))
            row = dict(base, from_user=users.get(action.actor_user_id, "Unknown"),
                       to_user=users.get(action.to_user_id, "Unknown"),
                       sent_at=action.created_at.strftime("%d %b %Y %H:%M"))
            if incoming:
                inbox[key] = row
            if outgoing:
                sent[key] = row
        all_files = dict(saved)
        all_files.update(inbox)
        all_files.update(sent)
        # Retain legacy manual files belonging to the user, even if never sent.
        for case in cases.values():
            if not case.email_id and case.created_by_user_id == user_id:
                key = f"case:{case.case_id}"
                all_files.setdefault(key, dict(key=key, email_id=None, case_id=case.case_id,
                    letter_no=case.receipt_no, subject=case.subject, date="",
                    saved_at=case.created_at.strftime("%d %b %Y %H:%M")))
        removed = {row.item_key for row in db.query(MailboxDeletion).filter_by(user_id=user_id)}
        return {name: [row for key, row in items.items() if key not in removed][::-1]
                for name, items in (("inbox", inbox), ("sent", sent), ("all", all_files))}


def delete_from_my_mailbox(session_token, item_keys):
    """Remove from the authenticated user's lists only; repeated calls are safe."""
    user_id = heartbeat(session_token)
    keys = set(item_keys or [])
    if not keys:
        raise ValueError("Select at least one letter.")
    visible = {row["key"] for row in mailbox_lists(user_id)["all"]}
    with get_session() as db:
        removed = {row.item_key for row in db.query(MailboxDeletion).filter_by(user_id=user_id)}
        if not keys.issubset(visible | removed):
            raise PermissionError("You can delete only letters available in your own lists.")
        for key in keys:
            db.execute(insert(MailboxDeletion).values(user_id=user_id, item_key=key)
                       .on_conflict_do_nothing(index_elements=["user_id", "item_key"]))
        db.commit()
        return len(keys - removed)
