import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import dak_router
import database
import workflow
from models import Base, DakTriage, Email, EmailBody, FileAction, FileCase, FileDraft, User


class TriageSendTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(bind=self.engine, autoflush=False)
        self.original = database.SessionLocal
        database.SessionLocal = self.factory
        with self.factory() as db:
            db.add_all([
                User(user_id=1, username="clerk", username_key="clerk",
                     password_hash="x", appointment="Clerk", section="Central Registry"),
                User(user_id=2, username="q1", username_key="q1",
                     password_hash="x", appointment="DAQMG", section="Q Branch"),
                User(user_id=3, username="q2", username_key="q2",
                     password_hash="x", appointment="AQMG", section="Q Branch"),
                User(user_id=4, username="a1", username_key="a1",
                     password_hash="x", appointment="GSO2", section="A Branch"),
            ])
            email = Email(letter_no="7012/101/Q2", subject="ATT OF VEHS",
                          sender="HQ 99 Sample Bde", date="12 Dec 2026",
                          document_hash="a" * 64)
            db.add(email)
            db.flush()
            db.add(EmailBody(email_id=email.email_id,
                             body="1. Units will move vehs by 20 Jan 2027."))
            db.commit()
            self.email_id = email.email_id

    def tearDown(self):
        database.SessionLocal = self.original
        self.engine.dispose()

    def test_suggested_and_confirmed_branch_are_stored_separately(self):
        item = dak_router.triage_email(self.email_id, 1, draft=False)
        self.assertEqual(item["suggested_branch"], "Q")
        self.assertIsNone(item["confirmed_branch"])

        case_ids = dak_router.confirm_and_send(self.email_id, 1, [2], "A", "Reviewed body")

        self.assertEqual(len(case_ids), 1)
        item = dak_router.get_triage(self.email_id)
        self.assertEqual(item["suggested_branch"], "Q")
        self.assertEqual(item["confirmed_branch"], "A")

    def test_confirm_sends_to_several_accounts_with_one_draft_each(self):
        dak_router.triage_email(self.email_id, 1, draft=False)

        case_ids = dak_router.confirm_and_send(
            self.email_id, 1, [2, 3], "Q", "Reviewed body"
        )

        self.assertEqual(len(case_ids), 2)
        with self.factory() as db:
            self.assertEqual(db.query(FileCase).filter_by(email_id=self.email_id).count(), 2)
            self.assertEqual(db.query(FileDraft).filter(FileDraft.case_id.in_(case_ids)).count(), 2)
            self.assertEqual(
                db.query(FileAction).filter(
                    FileAction.case_id.in_(case_ids), FileAction.action == "TRIAGE"
                ).count(),
                2,
            )
        item = dak_router.get_triage(self.email_id)
        self.assertEqual(item["confirmed_branch"], "Q")

    def test_confirm_is_atomic_when_one_recipient_already_has_the_letter(self):
        dak_router.triage_email(self.email_id, 1, draft=False)
        first = dak_router.confirm_and_send(self.email_id, 1, [2], "Q", "First body")

        with self.assertRaisesRegex(ValueError, "already been sent"):
            dak_router.confirm_and_send(self.email_id, 1, [4, 2], "Q", "Second body")

        with self.factory() as db:
            self.assertEqual(db.query(FileCase).filter_by(email_id=self.email_id).count(), 1)
            self.assertEqual(db.query(FileCase).filter_by(email_id=self.email_id).first().case_id, first[0])
            self.assertEqual(db.query(FileDraft).count(), 1)
            self.assertEqual(db.query(FileDraft).first().content, "First body")
            item = db.get(DakTriage, self.email_id)
            self.assertEqual(item.draft, "First body")

    def test_confirm_rejects_own_account_and_empty_recipients(self):
        dak_router.triage_email(self.email_id, 1, draft=False)
        with self.assertRaisesRegex(ValueError, "own account"):
            dak_router.confirm_and_send(self.email_id, 1, [1], "Q", "Body")
        with self.assertRaisesRegex(ValueError, "at least one account"):
            dak_router.confirm_and_send(self.email_id, 1, [], "Q", "Body")
        with self.assertRaisesRegex(ValueError, "branch A, G or Q"):
            dak_router.confirm_and_send(self.email_id, 1, [2], "X", "Body")


if __name__ == "__main__":
    unittest.main()
