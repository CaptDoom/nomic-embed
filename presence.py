"""Authenticated, office-scoped presence and database-backed profile pictures."""
from datetime import datetime, timedelta
from hashlib import sha256
from io import BytesIO
import secrets
import warnings

from PIL import Image, ImageOps, UnidentifiedImageError
from database import get_session
from models import User, UserPhoto, LoginSession


def _digest(token):
    return sha256((token or "").encode()).hexdigest()


def _actor(db, token):
    login = db.get(LoginSession, _digest(token))
    user = db.get(User, login.user_id) if login else None
    if not login or login.logged_out_at or not user or not user.is_active:
        raise ValueError("Your session has ended. Please log in again.")
    return login, user


def start_session(db, user_id):
    """Called only after credentials are verified, in the authentication transaction."""
    token = secrets.token_urlsafe(32)
    now = datetime.utcnow()
    db.add(LoginSession(session_id=_digest(token), user_id=user_id,
                        logged_in_at=now, last_seen_at=now))
    db.commit()
    return token


def heartbeat(token):
    with get_session() as db:
        login, user = _actor(db, token)
        login.last_seen_at = datetime.utcnow()
        db.commit()
        return user.user_id


def logout(token):
    with get_session() as db:
        login = db.get(LoginSession, _digest(token))
        if login and not login.logged_out_at:
            login.logged_out_at = datetime.utcnow()
            db.commit()


def list_activity(token):
    with get_session() as db:
        _, actor = _actor(db, token)
        users = db.query(User).filter(User.office_key == actor.office_key, User.is_active == 1).all()
        ids = [user.user_id for user in users]
        sessions = db.query(LoginSession).filter(LoginSession.user_id.in_(ids)).all()
        photos = {p.user_id: p.image for p in db.query(UserPhoto).filter(UserPhoto.user_id.in_(ids))}
        cutoff = datetime.utcnow() - timedelta(seconds=120)
        result = []
        for user in users:
            history = [s for s in sessions if s.user_id == user.user_id]
            result.append(dict(user_id=user.user_id, name=user.display_name or user.username,
                               appointment=user.appointment or "Unassigned", photo=photos.get(user.user_id),
                               last_login=max((s.logged_in_at for s in history), default=None),
                               online=any(s.logged_out_at is None and s.last_seen_at >= cutoff for s in history)))
        return sorted(result, key=lambda row: row["name"].casefold())


def remove_photo(token):
    """Remove only the authenticated user's photo; safe to repeat."""
    with get_session() as db:
        _, actor = _actor(db, token)
        photo = db.get(UserPhoto, actor.user_id)
        if photo is not None:
            db.delete(photo)
            db.commit()


def save_photo(token, data):
    # Resolve the owner from the credential, never from a user-supplied user_id.
    with get_session() as db:
        _, actor = _actor(db, token)
        if not data or len(data) > 5 * 1024 * 1024:
            raise ValueError("Choose an image no larger than 5 MB.")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(BytesIO(data)) as image:
                    if image.format not in {"JPEG", "PNG"}:
                        raise ValueError("Only JPG, JPEG and PNG images are supported.")
                    if image.width * image.height > 20_000_000:
                        raise ValueError("Image is too large. Use at most 20 megapixels.")
                    image.load()
                    clean = ImageOps.exif_transpose(image).convert("RGB")
                    clean.thumbnail((256, 256))
                    output = BytesIO()
                    clean.save(output, format="JPEG", quality=85)
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
            raise ValueError("Upload a valid, undamaged JPG or PNG image.") from error
        photo = db.get(UserPhoto, actor.user_id)
        if photo is None:
            photo = UserPhoto(user_id=actor.user_id)
            db.add(photo)
        photo.image = output.getvalue()
        db.commit()
