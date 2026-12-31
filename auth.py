"""Secure local account creation and password authentication."""

import base64
import hashlib
import hmac
import os
import re

from sqlalchemy.exc import IntegrityError

from database import get_session
from models import User


PASSWORD_SCHEME = "pbkdf2_sha256"
PASSWORD_ITERATIONS = 500_000
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")
SECURITY_QUESTIONS = (
    "What is your date of birth? (DD/MM/YYYY)",
    "What was the name of your first pet?",
    "What was the name of your first school?",
    "In which city were you born?",
)


def _username_key(username):
    return (username or "").strip().casefold()


def validate_account_input(username, password):
    """Validate account fields without exposing or storing the plain password."""
    clean_username = (username or "").strip()
    if not USERNAME_PATTERN.fullmatch(clean_username):
        raise ValueError(
            "Username must be 3-50 characters and use only letters, numbers, "
            "periods, underscores, or hyphens."
        )
    if len(password or "") < 8:
        raise ValueError("Password must contain at least 8 characters.")
    if len((password or "").encode("utf-8")) > 1024:
        raise ValueError("Password is too long.")
    return clean_username


def hash_password(password, *, salt=None, iterations=PASSWORD_ITERATIONS):
    """Hash a password with PBKDF2-SHA256 and a unique 16-byte salt."""
    salt = salt or os.urandom(16)
    derived_key = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return "$".join([
        PASSWORD_SCHEME,
        str(iterations),
        base64.urlsafe_b64encode(salt).decode("ascii"),
        base64.urlsafe_b64encode(derived_key).decode("ascii"),
    ])


def _normalise_security_answer(answer):
    """Make recovery answers insensitive to case and surrounding whitespace."""
    return " ".join((answer or "").strip().casefold().split())


def _validate_security_details(question, answer):
    if question not in SECURITY_QUESTIONS:
        raise ValueError("Choose a valid security question.")
    normalised_answer = _normalise_security_answer(answer)
    if len(normalised_answer) < 2:
        raise ValueError("Security answer must contain at least 2 characters.")
    return normalised_answer


def verify_password(password, stored_hash):
    """Verify a password using constant-time digest comparison."""
    try:
        scheme, iterations_text, salt_text, expected_text = stored_hash.split("$", 3)
        if scheme != PASSWORD_SCHEME:
            return False
        iterations = int(iterations_text)
        salt = base64.urlsafe_b64decode(salt_text.encode("ascii"))
        expected = base64.urlsafe_b64decode(expected_text.encode("ascii"))
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            (password or "").encode("utf-8"),
            salt,
            iterations,
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except (AttributeError, TypeError, ValueError):
        return False


def create_account(
    username,
    password,
    security_question=None,
    security_answer=None,
    display_name=None,
    appointment=None,
    section=None,
):
    """Create one active account with a case-insensitive unique username."""
    clean_username = validate_account_input(username, password)
    normalised_answer = _validate_security_details(
        security_question,
        security_answer,
    )
    if not (appointment or "").strip():
        raise ValueError("Appointment is required for official file routing.")
    if not (section or "").strip():
        raise ValueError("Section/branch is required for official file routing.")
    session = get_session()
    try:
        # Public registration never grants an administrator role.
        user = User(
            username=clean_username,
            username_key=_username_key(clean_username),
            password_hash=hash_password(password),
            security_question=security_question,
            security_answer_hash=hash_password(normalised_answer),
            display_name=(display_name or clean_username).strip(),
            appointment=appointment.strip(),
            section=section.strip(),
            role="USER",
            is_active=1,
        )
        session.add(user)
        session.commit()
        return {
            "user_id": user.user_id,
            "username": user.username,
            "display_name": user.display_name,
            "appointment": user.appointment,
            "section": user.section,
            "role": user.role,
        }
    except IntegrityError as error:
        session.rollback()
        raise ValueError("That username already exists. Choose another username.") from error
    finally:
        session.close()


def provision_super_admin(
    username,
    password,
    security_question,
    security_answer,
    display_name=None,
    appointment=None,
    section=None,
    setup_token=None,
):
    """Create the first Super Admin only through an owner-controlled setup token.

    The token is read from the local DAAK_SETUP_TOKEN environment variable.
    This function never promotes an existing account.
    """
    expected_token = os.environ.get("DAAK_SETUP_TOKEN", "")
    if len(expected_token) < 8:
        raise PermissionError("Super Admin setup is disabled. Set DAAK_SETUP_TOKEN first.")
    if not hmac.compare_digest((setup_token or "").encode("utf-8"), expected_token.encode("utf-8")):
        raise PermissionError("Invalid Super Admin setup token.")
    clean_username = validate_account_input(username, password)
    normalised_answer = _validate_security_details(security_question, security_answer)
    if not (appointment or "").strip():
        raise ValueError("Appointment is required for official file routing.")
    if not (section or "").strip():
        raise ValueError("Section/branch is required for official file routing.")
    session = get_session()
    try:
        if session.query(User).filter(User.role.in_(("ADMIN", "SUPER_ADMIN"))).first():
            raise ValueError("An administrator account already exists.")
        user = User(
            username=clean_username,
            username_key=_username_key(clean_username),
            password_hash=hash_password(password),
            security_question=security_question,
            security_answer_hash=hash_password(normalised_answer),
            display_name=(display_name or clean_username).strip(),
            appointment=appointment.strip(),
            section=section.strip(),
            role="SUPER_ADMIN",
            is_active=1,
        )
        session.add(user)
        session.commit()
        return {
            "user_id": user.user_id,
            "username": user.username,
            "display_name": user.display_name,
            "role": user.role,
        }
    except IntegrityError as error:
        session.rollback()
        raise ValueError("That username already exists. Choose another username.") from error
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def authenticate_account(username, password):
    """Return basic user identity when credentials are valid and active."""
    session = get_session()
    try:
        user = (
            session.query(User)
            .filter(User.username_key == _username_key(username))
            .first()
        )
        if not user or not user.is_active:
            return None
        if not verify_password(password or "", user.password_hash):
            return None
        from presence import start_session
        session_token = start_session(session, user.user_id)
        return {
            "session_token": session_token,
            "user_id": user.user_id,
            "username": user.username,
            "display_name": user.display_name or user.username,
            "appointment": user.appointment or "Unassigned",
            "section": user.section or "Unassigned",
            "role": user.role or "USER",
        }
    finally:
        session.close()


def replace_account_holder_name(user_id, display_name):
    """Replace only the incumbent name while preserving appointment credentials."""
    clean_name = " ".join((display_name or "").split())
    if not clean_name:
        raise ValueError("New user name is required.")
    if len(clean_name) > 100:
        raise ValueError("User name must be 100 characters or fewer.")

    session = get_session()
    try:
        user = (
            session.query(User)
            .filter(User.user_id == user_id, User.is_active == 1)
            .first()
        )
        if not user:
            raise ValueError("The appointment account is not active.")
        user.display_name = clean_name
        session.commit()
        return {
            "user_id": user.user_id,
            "username": user.username,
            "display_name": user.display_name,
            "appointment": user.appointment or "Unassigned",
            "section": user.section or "Unassigned",
        }
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_security_question(username):
    """Return the configured question, if recovery is available for the account."""
    session = get_session()
    try:
        user = (
            session.query(User)
            .filter(User.username_key == _username_key(username))
            .first()
        )
        if not user or not user.is_active or not user.security_answer_hash:
            return None
        return user.security_question
    finally:
        session.close()


def reset_password_with_security_answer(username, answer, new_password):
    """Reset a password only after validating the account's recovery answer."""
    validate_account_input(username, new_password)
    session = get_session()
    try:
        user = (
            session.query(User)
            .filter(User.username_key == _username_key(username))
            .first()
        )
        if (
            not user
            or not user.is_active
            or not user.security_answer_hash
            or not verify_password(
                _normalise_security_answer(answer),
                user.security_answer_hash,
            )
        ):
            return False
        user.password_hash = hash_password(new_password)
        session.commit()
        return True
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
