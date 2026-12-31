import os
import unittest
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import ask
import auth
import dak_router
import database
import workflow
from models import Base, DakTriage, Email, EmailBody, User


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(bind=self.engine, autoflush=False)
        self.original = database.SessionLocal
        database.SessionLocal = self.factory

    def tearDown(self):
        database.SessionLocal = self.original
        self.engine.dispose()

    def make_account(self, username, office_key="primary"):
        account = auth.create_account(
            username, "StrongPass123", auth.SECURITY_QUESTIONS[1], "Bruno",
            username, "Clerk", "Central Registry",
        )
        with self.factory() as db:
            user = db.get(User, account["user_id"])
            user.office_key = office_key
            db.commit()
        return account

    def test_public_registration_never_grants_admin(self):
        first = self.make_account("firstuser")
        second = self.make_account("seconduser")
        self.assertEqual(first["role"], "USER")
        self.assertEqual(second["role"], "USER")

    def test_super_admin_provisioning_needs_owner_token_and_runs_once(self):
        self.make_account("normaluser")
        args = (
            "owneradmin", "StrongPass123", auth.SECURITY_QUESTIONS[2],
            "School", "Owner", "CO", "Command",
        )
        with patch.dict(os.environ, {"DAAK_SETUP_TOKEN": ""}):
            with self.assertRaisesRegex(PermissionError, "disabled"):
                auth.provision_super_admin(*args, setup_token="x")
        with patch.dict(os.environ, {"DAAK_SETUP_TOKEN": "local-secret-token"}):
            with self.assertRaisesRegex(PermissionError, "Invalid"):
                auth.provision_super_admin(*args, setup_token="wrong-token")
            account = auth.provision_super_admin(*args, setup_token="local-secret-token")
            self.assertEqual(account["role"], "SUPER_ADMIN")
            with self.assertRaisesRegex(ValueError, "already exists"):
                auth.provision_super_admin(
                    "anotherowner", "StrongPass123", auth.SECURITY_QUESTIONS[2],
                    "School", "Other", "CO", "Command", setup_token="local-secret-token",
                )

    def test_inactive_account_is_refused_by_backend_operations(self):
        actor = self.make_account("clerkuser")
        recipient = self.make_account("quser")
        with self.factory() as db:
            email = Email(letter_no="2002/2/G", subject="Training",
                          document_hash="b" * 64)
            db.add(email)
            db.flush()
            db.add(EmailBody(email_id=email.email_id, body="1. Text."))
            user = db.get(User, actor["user_id"])
            user.is_active = 0
            db.commit()
            email_id = email.email_id

        with self.assertRaisesRegex(PermissionError, "active account"):
            dak_router.triage_email(email_id, actor["user_id"], draft=False)
        with self.assertRaisesRegex(PermissionError, "active account"):
            dak_router.confirm_and_send(email_id, actor["user_id"], [recipient["user_id"]], "Q", "Body")
        with self.assertRaisesRegex(PermissionError, "active account"):
            workflow.route_uploaded_email(email_id, actor["user_id"], recipient["user_id"])
        with self.assertRaisesRegex(PermissionError, "active account"):
            ask.generate_reply_report(email_id, actor_user_id=actor["user_id"])
        with self.assertRaisesRegex(PermissionError, "active account"):
            workflow.list_cases(actor["user_id"])

    def test_recipient_from_another_office_is_refused(self):
        actor = self.make_account("clerkuser", office_key="office-a")
        same = self.make_account("sameoffice", office_key="office-a")
        other = self.make_account("otheroffice", office_key="office-b")
        with self.factory() as db:
            email = Email(letter_no="2002/2/G", subject="Training",
                          document_hash="c" * 64)
            db.add(email)
            db.commit()
            email_id = email.email_id

        with self.assertRaisesRegex(PermissionError, "own office"):
            dak_router.confirm_and_send(email_id, actor["user_id"], [other["user_id"]], "Q", "Body")
        with self.assertRaisesRegex(PermissionError, "own office"):
            workflow.route_uploaded_email(email_id, actor["user_id"], other["user_id"])
        with self.factory() as db:
            self.assertEqual(db.query(DakTriage).count(), 0)

        recipients = workflow.list_active_users(exclude_user_id=actor["user_id"])
        self.assertEqual([item["user_id"] for item in recipients], [same["user_id"]])
        case_ids = dak_router.confirm_and_send(email_id, actor["user_id"], [same["user_id"]], "Q", "Body")
        self.assertEqual(len(case_ids), 1)


if __name__ == "__main__":
    unittest.main()
