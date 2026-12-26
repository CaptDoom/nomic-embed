import unittest
from unittest.mock import patch
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import database
import fast_summary
from models import Base, Email, EmailBody, SummaryCache


class FastSummaryTests(unittest.TestCase):
    def test_actions_deadlines_and_deduplication(self):
        body = "HEADQUARTERS TRAINING OFFICE\nHEADQUARTERS TRAINING OFFICE\nPage 1 of 2\nPlease submit the training details by 20 Apr 2026.\nThe venue is the main hall."
        result = fast_summary.extract_summary(body, "Training details")
        self.assertIn("Please submit the training details by 20 Apr 2026.", result)
        self.assertIn("Possible deadlines (verify)\n• Please submit", result)
        self.assertNotIn("Page 1 of 2", result)
        self.assertIn("original wording", result)

    def test_missing_and_uncertain_fields(self):
        self.assertIn("No readable text", fast_summary.extract_summary(""))
        result = fast_summary.extract_summary("The meeting occurred on 20 Apr 2026.")
        self.assertIn("Possible deadlines (verify)\n" + fast_summary.UNKNOWN, result)
        self.assertIn("Possible required actions (verify)\n" + fast_summary.UNKNOWN, result)

    def test_cache_reuse_and_invalidation(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine)
        with factory() as db:
            db.add(Email(email_id=1, letter_no="A/1", subject="Training", document_hash="a" * 64))
            db.add(EmailBody(email_id=1, body="Please submit the training details by 20 Apr 2026."))
            db.commit()
        with patch.object(database, "SessionLocal", factory):
            original = fast_summary.summarise_letter(1)
            with patch.object(fast_summary, "extract_summary", side_effect=AssertionError("Cache miss")):
                self.assertEqual(original, fast_summary.summarise_letter(1))
            with factory() as db:
                db.query(EmailBody).first().body = "Please submit the training details by 25 Apr 2026."
                db.commit()
            updated = fast_summary.summarise_letter(1)
            self.assertIn("25 Apr 2026", updated)
            self.assertNotEqual(original, updated)
            with self.assertRaises(ValueError):
                fast_summary.summarise_letter(99)
        engine.dispose()


if __name__ == "__main__":
    unittest.main()
