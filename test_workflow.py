import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import auth
import database
import workflow
from models import Base, Email, EmailBody, FileCase, FileAction, CaseReceipt


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.test_session = sessionmaker(bind=self.engine, autoflush=False)
        self.original_session_factory = database.SessionLocal
        database.SessionLocal = self.test_session
        self.clerk = auth.create_account(
            "clerk", "StrongPass123", auth.SECURITY_QUESTIONS[1], "Bruno",
            "Receipt Clerk", "Dealing Clerk", "Central Registry",
        )
        self.q_officer = auth.create_account(
            "qofficer", "StrongPass123", auth.SECURITY_QUESTIONS[2], "School",
            "Q Officer", "Q Officer", "Q Branch",
        )
        self.co = auth.create_account(
            "commandingofficer", "StrongPass123", auth.SECURITY_QUESTIONS[3], "Delhi",
            "Commanding Officer", "CO", "Command",
        )

    def tearDown(self):
        database.SessionLocal = self.original_session_factory
        self.engine.dispose()

    def test_duplicate_manual_receipt_is_friendly_and_preserves_original(self):
        args = ("1", "Original subject", "Details", "Post", self.clerk["user_id"], self.co["user_id"])
        original = workflow.create_case(*args)
        with self.assertRaisesRegex(ValueError, "already exists"):
            workflow.create_case(" 1 ", "Different subject", "", "Post", self.clerk["user_id"], self.co["user_id"])
        self.assertEqual(workflow.get_case(original)["subject"], "Original subject")
        with self.test_session() as db:
            self.assertEqual(db.query(FileCase).count(), 1)
            self.assertEqual(db.query(FileAction).count(), 1)
        self.assertGreater(workflow.create_case("2", *args[1:]), original)

    def test_blank_receipts_generate_distinct_numbers(self):
        args = ("Subject", "Details", "Post", self.clerk["user_id"], self.co["user_id"])
        first = workflow.create_case("", *args)
        second = workflow.create_case(" ", *args)
        self.assertNotEqual(workflow.get_case(first)["receipt_no"], workflow.get_case(second)["receipt_no"])

    def test_route_handles_colliding_suffixes(self):
        with self.test_session() as db:
            email = Email(letter_no="COLLISION", subject="Routing", document_hash="f" * 64)
            db.add(email)
            db.flush()
            email_id = email.email_id
            db.add(EmailBody(email_id=email_id, body="Please take action."))
            db.commit()
        holder = self.co["user_id"]
        base = f"COLLISION-{email_id}-{holder}"
        for receipt in ("COLLISION", base, base + "-2"):
            workflow.create_case(receipt, "Other case", "", "Post", self.clerk["user_id"], holder)
        created = workflow.route_uploaded_email(email_id, self.clerk["user_id"], holder)
        self.assertEqual(workflow.get_case(created)["receipt_no"], base + "-3")
        with self.assertRaisesRegex(ValueError, "already been sent"):
            workflow.route_uploaded_email(email_id, self.clerk["user_id"], holder)

    def test_create_draft_forward_approve_and_track(self):
        case_id = workflow.create_case(
            "R/001", "Quartermaster clothing demand", "Q branch action",
            "Email", self.clerk["user_id"], self.q_officer["user_id"],
        )
        inbox = workflow.list_cases(self.q_officer["user_id"], "inbox")
        self.assertEqual(inbox[0]["case_id"], case_id)

        draft_id = workflow.save_draft(
            case_id, self.q_officer["user_id"], "Official letter", "Draft response"
        )
        self.assertGreater(draft_id, 0)
        workflow.sign_latest_draft(case_id, self.q_officer["user_id"])
        workflow.act_on_case(
            case_id, self.q_officer["user_id"], "FORWARD", "For approval",
            self.co["user_id"],
        )
        workflow.act_on_case(case_id, self.co["user_id"], "APPROVE", "Approved")

        case = workflow.get_case(case_id)
        self.assertEqual(case["status"], "APPROVED")
        self.assertEqual(case["holder"], "Commanding Officer")
        self.assertEqual(len(case["signatures"]), 1)
        self.assertEqual(
            [item["action"] for item in case["actions"]],
            ["APPROVE", "FORWARD", "SIGN", "DRAFT", "CREATE"],
        )

    def test_return_and_reject_require_reasons(self):
        case_id = workflow.create_case(
            "R/002", "Administrative case", "Action required", "Post",
            self.clerk["user_id"], self.q_officer["user_id"],
        )
        with self.assertRaisesRegex(ValueError, "Reasons"):
            workflow.act_on_case(
                case_id, self.q_officer["user_id"], "RETURN", "",
                self.clerk["user_id"],
            )
        with self.assertRaisesRegex(ValueError, "Reasons"):
            workflow.act_on_case(case_id, self.q_officer["user_id"], "REJECT", "")

    def test_route_uploaded_email_to_appointment(self):
        session = self.test_session()
        email = Email(
            letter_no="9D/UPLOAD/1",
            subject="Quartermaster clothing demand",
            document_hash="a" * 64,
            source_filename="demand.pdf",
            source_filepath="emails/demand.pdf",
        )
        session.add(email)
        session.flush()
        session.add(EmailBody(email_id=email.email_id, body="Supply action required."))
        session.commit()
        email_id = email.email_id
        session.close()

        case_id = workflow.route_uploaded_email(
            email_id, self.clerk["user_id"], self.q_officer["user_id"]
        )
        case = workflow.get_case(case_id)
        self.assertEqual(case["email_id"], email_id)
        self.assertEqual(case["holder"], "Q Officer")
        with self.assertRaisesRegex(ValueError, "already been sent"):
            workflow.route_uploaded_email(
                email_id, self.clerk["user_id"], self.q_officer["user_id"]
            )

    def test_send_saved_email_creates_then_forwards(self):
        session = self.test_session()
        email = Email(
            letter_no="9D/SAVED/1",
            subject="Saved database letter",
            document_hash="b" * 64,
            source_filename="saved.pdf",
            source_filepath="emails/saved.pdf",
        )
        session.add(email)
        session.flush()
        session.add(EmailBody(email_id=email.email_id, body="Saved letter body."))
        session.commit()
        email_id = email.email_id
        session.close()

        case_id, action = workflow.send_saved_email(
            email_id, self.clerk["user_id"], self.q_officer["user_id"]
        )
        self.assertEqual(action, "sent")
        forwarded_case_id, action = workflow.send_saved_email(
            email_id, self.q_officer["user_id"], self.co["user_id"]
        )
        self.assertEqual(forwarded_case_id, case_id)
        self.assertEqual(action, "forwarded")
        self.assertEqual(workflow.get_case(case_id)["holder"], "Commanding Officer")

    def test_distribute_same_letter_to_multiple_appointments(self):
        session = self.test_session()
        email = Email(
            letter_no="9D/MULTI/1",
            subject="Common action letter",
            document_hash="c" * 64,
            source_filename="multi.pdf",
            source_filepath="emails/multi.pdf",
        )
        session.add(email)
        session.flush()
        session.add(EmailBody(email_id=email.email_id, body="Action by all."))
        session.commit()
        email_id = email.email_id
        session.close()

        sent, skipped = workflow.distribute_saved_email(
            email_id,
            self.clerk["user_id"],
            [self.q_officer["user_id"], self.co["user_id"]],
        )
        self.assertEqual(len(sent), 2)
        self.assertEqual(skipped, [])
        holders = {
            workflow.get_case(item["case_id"])["holder"] for item in sent
        }
        self.assertEqual(holders, {"Q Officer", "Commanding Officer"})

        sent_again, skipped = workflow.distribute_saved_email(
            email_id,
            self.clerk["user_id"],
            [self.q_officer["user_id"], self.co["user_id"]],
        )
        self.assertEqual(sent_again, [])
        self.assertEqual(len(skipped), 2)

    def test_creator_can_delete_case_without_deleting_source_letter(self):
        session = self.test_session()
        email = Email(
            letter_no="9D/DELETE/1",
            subject="Deletable electronic copy",
            document_hash="d" * 64,
            source_filename="delete.pdf",
            source_filepath="emails/delete.pdf",
        )
        session.add(email)
        session.flush()
        session.add(EmailBody(email_id=email.email_id, body="Keep source."))
        session.commit()
        email_id = email.email_id
        session.close()

        case_id = workflow.route_uploaded_email(
            email_id, self.clerk["user_id"], self.q_officer["user_id"]
        )
        with self.assertRaises(PermissionError):
            workflow.delete_case(case_id, self.q_officer["user_id"])
        workflow.delete_case(case_id, self.clerk["user_id"])
        self.assertIsNone(workflow.get_case(case_id))
        self.assertIsNotNone(database.get_email_details(email_id))

    def test_creator_can_bulk_delete_multiple_cases(self):
        first = workflow.create_case(
            "R/BULK/1", "First", "", "Upload",
            self.clerk["user_id"], self.q_officer["user_id"],
        )
        second = workflow.create_case(
            "R/BULK/2", "Second", "", "Upload",
            self.clerk["user_id"], self.co["user_id"],
        )
        deleted = workflow.delete_cases(
            [first, second], self.clerk["user_id"]
        )
        self.assertEqual(deleted, 2)
        self.assertIsNone(workflow.get_case(first))
        self.assertIsNone(workflow.get_case(second))

    def test_eoffice_file_lifecycle_notes_correspondence_and_dispatch(self):
        session = self.test_session()
        email = Email(
            letter_no="9D/CORR/1", subject="Supporting correspondence",
            document_hash="e" * 64, source_filename="support.pdf",
            source_filepath="emails/support.pdf",
        )
        session.add(email); session.flush()
        session.add(EmailBody(email_id=email.email_id, body="Supporting facts."))
        session.commit(); email_id = email.email_id; session.close()

        case_id = workflow.create_case(
            "R/EOFFICE/1", "Policy case", "For examination", "Email",
            self.clerk["user_id"], self.clerk["user_id"],
        )
        workflow.update_file_classification(
            case_id, self.clerk["user_id"], "Administration", "Policy",
            "General instructions", "General", "9D/ADM/1",
        )
        self.assertEqual(
            workflow.attach_receipt(case_id, email_id, self.clerk["user_id"]), 1
        )
        self.assertEqual(
            workflow.add_note(case_id, self.clerk["user_id"], "Submitted please.", True), 1
        )
        workflow.save_draft(
            case_id, self.clerk["user_id"], "Official letter", "Approved text"
        )
        workflow.sign_latest_draft(case_id, self.clerk["user_id"])
        dispatch_id = workflow.dispatch_latest_draft(
            case_id, self.clerk["user_id"], "D/001", "Email",
            "Headquarters", "Q Branch", True,
        )
        self.assertGreater(dispatch_id, 0)
        workflow.set_case_lifecycle(
            case_id, self.clerk["user_id"], "CLOSED", "Action completed"
        )

        case = workflow.get_case(case_id)
        self.assertEqual(case["file_no"], "9D/ADM/1")
        self.assertEqual(case["lifecycle_state"], "CLOSED")
        self.assertEqual(len(case["notes"]), 1)
        self.assertEqual(case["notes"][0]["colour"], "GREEN")
        self.assertEqual(len(case["receipts"]), 1)
        self.assertEqual(len(case["dispatches"]), 1)
        self.assertEqual(len(case["acknowledgements"]), 1)

        workflow.set_case_lifecycle(case_id, self.clerk["user_id"], "ACTIVE")
        self.assertEqual(workflow.get_case(case_id)["lifecycle_state"], "ACTIVE")


if __name__ == "__main__":
    unittest.main()
