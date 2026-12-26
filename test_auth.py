import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import auth
import database
from models import Base, User


class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.test_session = sessionmaker(bind=self.engine, autoflush=False)
        self.original_session_factory = database.SessionLocal
        database.SessionLocal = self.test_session

    def tearDown(self):
        database.SessionLocal = self.original_session_factory
        self.engine.dispose()

    def test_create_account_and_case_insensitive_login(self):
        account = auth.create_account(
            "Jatin.User",
            "StrongPass123",
            auth.SECURITY_QUESTIONS[1],
            "Bruno",
            "Jatin User", "Q Officer", "Q Branch",
        )
        self.assertEqual(account["username"], "Jatin.User")

        authenticated = auth.authenticate_account("jatin.user", "StrongPass123")
        self.assertEqual(authenticated["user_id"], account["user_id"])

        session = self.test_session()
        stored = session.query(User).one()
        self.assertNotEqual(stored.password_hash, "StrongPass123")
        self.assertTrue(stored.password_hash.startswith("pbkdf2_sha256$"))
        session.close()

    def test_wrong_password_and_inactive_account_are_rejected(self):
        account = auth.create_account(
            "authorised_user", "StrongPass123", auth.SECURITY_QUESTIONS[2], "DPS",
            "Authorised User", "Clerk", "Administration",
        )
        self.assertIsNone(
            auth.authenticate_account("authorised_user", "incorrect-password")
        )

        session = self.test_session()
        user = session.query(User).filter(User.user_id == account["user_id"]).one()
        user.is_active = 0
        session.commit()
        session.close()
        self.assertIsNone(
            auth.authenticate_account("authorised_user", "StrongPass123")
        )

    def test_duplicate_username_is_rejected_without_case_sensitivity(self):
        auth.create_account(
            "DakAdmin", "StrongPass123", auth.SECURITY_QUESTIONS[3], "Delhi",
            "Dak Admin", "Adjutant", "Administration",
        )
        with self.assertRaisesRegex(ValueError, "already exists"):
            auth.create_account(
                "dakadmin", "AnotherPass123", auth.SECURITY_QUESTIONS[3], "Delhi",
                "Dak Admin", "Adjutant", "Administration",
            )

    def test_short_password_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "at least 8"):
            auth.create_account(
                "new_user", "short", auth.SECURITY_QUESTIONS[0], "01/01/2000",
                "New User", "Clerk", "Administration",
            )

    def test_password_can_be_reset_with_case_insensitive_security_answer(self):
        auth.create_account(
            "reset_user", "OldPassword123", auth.SECURITY_QUESTIONS[1], "Mr Fluffy",
            "Reset User", "Clerk", "Administration",
        )

        self.assertEqual(
            auth.get_security_question("RESET_USER"),
            auth.SECURITY_QUESTIONS[1],
        )
        self.assertFalse(
            auth.reset_password_with_security_answer(
                "reset_user", "wrong", "NewPassword123"
            )
        )
        self.assertTrue(
            auth.reset_password_with_security_answer(
                "reset_user", "  MR   FLUFFY ", "NewPassword123"
            )
        )
        self.assertIsNone(auth.authenticate_account("reset_user", "OldPassword123"))
        self.assertIsNotNone(
            auth.authenticate_account("reset_user", "NewPassword123")
        )

    def test_replace_holder_name_preserves_appointment_login_and_password(self):
        account = auth.create_account(
            "q_branch", "SamePassword123", auth.SECURITY_QUESTIONS[1], "Bruno",
            "Maj Nitish", "Q Officer", "Q Branch",
        )

        updated = auth.replace_account_holder_name(
            account["user_id"], "Lt Col Sandeep"
        )
        self.assertEqual(updated["display_name"], "Lt Col Sandeep")
        self.assertEqual(updated["username"], "q_branch")
        self.assertEqual(updated["appointment"], "Q Officer")

        authenticated = auth.authenticate_account("q_branch", "SamePassword123")
        self.assertEqual(authenticated["display_name"], "Lt Col Sandeep")
        self.assertEqual(authenticated["appointment"], "Q Officer")


if __name__ == "__main__":
    unittest.main()
