import unittest
from datetime import datetime, timedelta
from io import BytesIO
from unittest.mock import patch

from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
import auth
import database
import presence
from models import Base, User, LoginSession, UserPhoto


class PresenceTests(unittest.TestCase):
    def test_remove_photo_is_owner_scoped_and_idempotent(self):
        image = BytesIO()
        Image.new("RGB", (30, 30), "red").save(image, format="PNG")
        second = auth.authenticate_account("user2", "Password123")["session_token"]
        presence.save_photo(self.token, image.getvalue())
        presence.save_photo(second, image.getvalue())
        with self.assertRaises(ValueError):
            presence.remove_photo("invalid")
        presence.remove_photo(self.token)
        presence.remove_photo(self.token)
        with self.factory() as db:
            self.assertIsNone(db.get(UserPhoto, 1))
            self.assertIsNotNone(db.get(UserPhoto, 2))
        self.assertIsNone(presence.list_activity(self.token)[0]["photo"])

    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:", poolclass=StaticPool,
                                    connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(bind=self.engine)
        self.patch = patch.object(database, "SessionLocal", self.factory)
        self.patch.start()
        with self.factory() as db:
            db.add_all([User(user_id=i, username=f"user{i}", username_key=f"user{i}",
                            password_hash=auth.hash_password("Password123"),
                            office_key="primary" if i < 3 else "other") for i in range(1, 4)])
            db.commit()
        self.token = auth.authenticate_account("user1", "Password123")["session_token"]

    def tearDown(self):
        self.patch.stop()
        self.engine.dispose()

    def test_scope_and_no_login(self):
        rows = presence.list_activity(self.token)
        self.assertEqual({r["user_id"] for r in rows}, {1, 2})
        self.assertTrue(rows[0]["online"])
        self.assertIsNone(rows[1]["last_login"])
        self.assertFalse(rows[1]["online"])

    def test_timeout_heartbeat_multiple_sessions_and_logout(self):
        with self.factory() as db:
            first = db.get(LoginSession, presence._digest(self.token))
            original_login = first.logged_in_at
            first.last_seen_at = datetime.utcnow() - timedelta(seconds=121)
            db.commit()
        self.assertFalse(presence.list_activity(self.token)[0]["online"])
        presence.heartbeat(self.token)
        self.assertTrue(presence.list_activity(self.token)[0]["online"])
        with self.factory() as db:
            self.assertEqual(db.get(LoginSession, presence._digest(self.token)).logged_in_at, original_login)
        second = auth.authenticate_account("user1", "Password123")["session_token"]
        viewer = auth.authenticate_account("user2", "Password123")["session_token"]
        presence.logout(self.token)
        self.assertTrue(presence.list_activity(viewer)[0]["online"])
        presence.logout(second)
        self.assertFalse(presence.list_activity(viewer)[0]["online"])
        with self.assertRaises(ValueError):
            presence.heartbeat(second)

    def test_photo_validation_ownership_and_persistence(self):
        image = BytesIO()
        Image.new("RGB", (30, 30), "red").save(image, format="PNG")
        presence.save_photo(self.token, image.getvalue())
        with self.factory() as db:
            self.assertIsNotNone(db.get(UserPhoto, 1))
            self.assertIsNone(db.get(UserPhoto, 2))
        second = auth.authenticate_account("user1", "Password123")["session_token"]
        self.assertTrue(presence.list_activity(second)[0]["photo"].startswith(b"\xff\xd8"))
        for data in (b"not an image", b"x" * (5 * 1024 * 1024 + 1)):
            with self.assertRaises(ValueError):
                presence.save_photo(self.token, data)
        with self.assertRaises(ValueError):
            presence.save_photo("invalid", image.getvalue())

    def test_inactive_and_invalid_sessions_rejected(self):
        self.assertIsNone(auth.authenticate_account("user1", "wrong"))
        with self.factory() as db:
            db.get(User, 1).is_active = 0
            db.commit()
        for token in (self.token, "forged"):
            with self.assertRaises(ValueError):
                presence.list_activity(token)

    def test_page_renders_profile_and_right_panel(self):
        from pathlib import Path
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_file(str(Path(__file__).parent / "ui.py"), default_timeout=20)
        app.session_state["authenticated_user_id"] = 1
        app.session_state["authenticated_username"] = "user1"
        app.session_state["presence_token"] = self.token
        with patch.object(database, "create_database"):
            app.run()
        self.assertEqual(len(app.exception), 0)
        self.assertTrue(any(s.value == "Users and Login Status" for s in app.subheader))
        self.assertTrue(any(b.label == "Save profile photo" for b in app.button))
        self.assertTrue(any(b.label == "Save profile photo" for b in app.sidebar.button))
        self.assertFalse(any(b.label == "Save profile photo" for b in app.main.button))

    def test_saved_letter_send_is_only_in_explore_and_search_filters(self):
        from pathlib import Path
        from streamlit.testing.v1 import AppTest
        import explore_ui
        letters = [
            dict(key="letter:1", email_id=1, letter_no="ABC/1", subject="Training"),
            dict(key="letter:2", email_id=2, letter_no="XYZ/2", subject="Medical advance"),
        ]
        details = dict(letter_no="ABC/1", subject="Training", date="", sender="", receiver="",
                       body="Body", related=[], logs=[])
        seen = []

        def fake_picker(rows, key, recipients=None):
            seen.append([row["letter_no"] for row in rows])
            return None

        app = AppTest.from_file(str(Path(__file__).parent / "ui.py"), default_timeout=20)
        app.session_state["authenticated_user_id"] = 1
        app.session_state["authenticated_username"] = "user1"
        app.session_state["presence_token"] = self.token
        with patch.object(database, "create_database"), \
             patch.object(explore_ui, "mailbox_lists", return_value={"all": letters, "inbox": [], "sent": []}), \
             patch.object(explore_ui, "pick_letter", side_effect=fake_picker), \
             patch.object(database, "get_email_details", return_value=details):
            app.run()
            self.assertEqual(len(app.exception), 0)
            upload, explore, _ = app.tabs
            label = "Search saved letters by subject or letter number"
            self.assertFalse(any(t.label == label for t in upload.text_input))
            self.assertTrue(any(t.label == label for t in explore.text_input))
            self.assertEqual(seen[-1], ["ABC/1", "XYZ/2"])
            app.text_input(key="explore_letter_search").set_value("medical").run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(seen[-1], ["XYZ/2"])
            calls = len(seen)
            app.text_input(key="explore_letter_search").set_value("no match").run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(len(seen), calls)
            self.assertTrue(any("No matching letters found" in str(i.value) for i in app.info))
            self.assertTrue(any(s.value == "Find and view original letters" for s in app.subheader))


if __name__ == "__main__":
    unittest.main()
