import json
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
import requests
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import database
import metadata_ai
from models import Base, User, Email, EmailBody
from search import search_letters
from search_index import ensure_search_index


class SmartPipelineTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        with self.engine.begin() as connection:
            ensure_search_index(connection)
            ensure_search_index(connection)
        self.factory = sessionmaker(bind=self.engine)
        self.patcher = patch.object(database, "SessionLocal", self.factory)
        self.patcher.start()
        with self.factory() as db:
            db.add(User(user_id=1, username="tester", username_key="tester", password_hash="test"))
            db.add(Email(email_id=1, letter_no="1001/5/GS(Ops)", subject="Medical advance", document_hash="a"*64))
            db.add(EmailBody(email_id=1, body="Submit hospital bills before reimbursement."))
            db.commit()

    def tearDown(self):
        self.patcher.stop()
        self.engine.dispose()

    @patch("search.retrieve")
    def test_exact_and_full_text_skip_ai(self, retrieve):
        for query, expected in [("1001 5 gs ops", "Exact number"), ("hospital bill", "Keyword"), ("MEDICAL", "Keyword")]:
            rows, _ = search_letters(query, 1)
            self.assertEqual(rows[0]["match_type"], expected)
        retrieve.assert_not_called()

    @patch("search.retrieve")
    def test_semantic_fallback_and_failure(self, retrieve):
        retrieve.return_value = [{"metadata": {"email_id": 1}}]
        rows, message = search_letters("treatment money", 1)
        self.assertEqual(rows[0]["match_type"], "Meaning suggestion")
        self.assertIn("not exact", message)
        retrieve.side_effect = RuntimeError("offline")
        rows, message = search_letters("unrelated topic", 1)
        self.assertEqual(rows, [])
        self.assertIn("unavailable", message)

    def test_index_updates_and_access_checks(self):
        with self.factory() as db:
            db.query(EmailBody).first().body = "Annual sports nominations."
            db.commit()
        self.assertEqual(search_letters("hospital", 1, False)[0], [])
        self.assertEqual(len(search_letters("sports", 1, False)[0]), 1)
        with self.assertRaises(PermissionError):
            search_letters("sports", 99)
        with self.factory() as db:
            db.delete(db.get(Email, 1))
            db.commit()
        self.assertEqual(search_letters("sports", 1, False)[0], [])

    @patch("metadata_ai.requests.post")
    def test_complete_metadata_skips_ai(self, post):
        original = dict(subject="Training", letter_no="A/1", sender="HQ", receiver="Unit", date="1 Jan 2026")
        self.assertEqual(metadata_ai.refine_metadata(original, "Routine information."), original)
        post.assert_not_called()

    @patch("metadata_ai.requests.post")
    def test_evidence_cache_and_reference_not_own_number(self, post):
        source = "From: Training Office\nTo: Section heads\nRef your letter B/2.\nSubmit nominations by 25 September 2026."
        payload = {
            "sender": {"value": "Training Office", "evidence": "From: Training Office"},
            "receiver": {"value": "Invented person", "evidence": "To: Section heads"},
            "letter_no": {"value": "B/2", "evidence": "Ref your letter B/2."},
            "deadline": {"value": "25 September 2026", "evidence": "Submit nominations by 25 September 2026."},
        }
        post.return_value.json.return_value = {"message": {"content": json.dumps(payload)}}
        first = metadata_ai.refine_metadata({}, source)
        self.assertEqual(first["sender"], "Training Office")
        self.assertEqual(first["deadline"], "25 September 2026")
        self.assertNotIn("receiver", first)
        self.assertNotIn("letter_no", first)
        self.assertEqual(first, metadata_ai.refine_metadata({}, source))
        self.assertEqual(post.call_count, 1)

    @patch("metadata_ai.requests.post", side_effect=requests.ConnectionError())
    def test_metadata_offline_preserves_rules(self, post):
        original = {"subject": "Medical advance"}
        self.assertEqual(metadata_ai.refine_metadata(original, "Some document text."), original)

    def test_existing_database_migration_preserves_letter_and_builds_index(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "emails.db"
            engine = create_engine(f"sqlite:///{path.as_posix()}")
            Base.metadata.create_all(engine)
            with engine.begin() as connection:
                connection.exec_driver_sql("INSERT INTO emails (email_id,letter_no,subject,document_hash,created_at) VALUES (7,'X/7','Old letter','oldhash',CURRENT_TIMESTAMP)")
                connection.exec_driver_sql("INSERT INTO email_body (email_id,body) VALUES (7,'Historic training instruction')")
                connection.exec_driver_sql("ALTER TABLE emails DROP COLUMN deadline")
            with patch.object(database, "engine", engine), patch.object(database, "DATABASE_PATH", path):
                database.create_database()
                database.create_database()
            with engine.connect() as connection:
                self.assertEqual(connection.exec_driver_sql("SELECT count(*) FROM emails").scalar(), 1)
                self.assertEqual(connection.exec_driver_sql("SELECT rowid FROM letter_fts WHERE letter_fts MATCH 'training'").scalar(), 7)
            self.assertEqual(len(list((path.parent / "backups").glob("*.db"))), 1)
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
