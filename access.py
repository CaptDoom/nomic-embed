"""Backend authorisation checks resolved from the database on every call."""

from models import User


def require_active_user(session, user_id):
    """Return the active account for user_id or refuse the operation."""
    user = session.get(User, user_id) if user_id is not None else None
    if not user or not user.is_active:
        raise PermissionError("Sign in with an active account.")
    return user


def require_recipient(session, actor, recipient_id):
    """Return an active recipient in the actor's own office."""
    recipient = require_active_user(session, recipient_id)
    if recipient.office_key != actor.office_key:
        raise PermissionError("Choose an account in your own office.")
    return recipient
