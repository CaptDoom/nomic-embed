import unittest
from unittest.mock import patch
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from models import Base, User, Email, EmailBody, MailboxDeletion, FileCase
import database
import workflow
from letter_mailbox import mailbox_lists, delete_from_my_mailbox
from presence import start_session


class LetterMailboxTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(bind=self.engine)
        self.patcher = patch.object(database, "SessionLocal", self.factory)
        self.patcher.start()
        with self.factory() as db:
            for i in range(1, 4):
                db.add(User(user_id=i, username=f"user{i}", username_key=f"user{i}", password_hash="test"))
            for i in range(1, 3):
                db.add(Email(email_id=i, letter_no=f"L/{i}", subject=f"Letter {i}", document_hash=str(i)*64))
                db.add(EmailBody(email_id=i, body="Please read this letter."))
            db.commit()
            self.token = start_session(db, 1)

    def tearDown(self):
        self.patcher.stop()
        self.engine.dispose()

    def test_received_sent_unique_total_and_saved_only(self):
        first = workflow.route_uploaded_email(1, 1, 2)
        workflow.route_uploaded_email(1, 1, 3)
        self.assertEqual(len(mailbox_lists(1)["sent"]), 1)
        self.assertEqual(len(mailbox_lists(1)["all"]), 2)
        self.assertEqual(len(mailbox_lists(2)["inbox"]), 1)
        workflow.act_on_case(first, 2, "FORWARD", "", 3)
        self.assertEqual(len(mailbox_lists(2)["inbox"]), 1)
        self.assertEqual(len(mailbox_lists(2)["sent"]), 1)
        self.assertEqual(len(mailbox_lists(3)["inbox"]), 1)

    def test_unrelated_manual_case_not_exposed(self):
        workflow.create_case("manual", "Private case", "", "Post", 2, 3)
        self.assertEqual(len(mailbox_lists(1)["all"]), 2)
        self.assertEqual(len(mailbox_lists(2)["all"]), 3)

    def test_simple_screen_has_only_requested_tabs(self):
        from streamlit.testing.v1 import AppTest
        def screen():
            from workflow_ui import render_file_tracking
            render_file_tracking(1)
        app = AppTest.from_function(screen).run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual([tab.label for tab in app.tabs], ["My Inbox (0)", "Files Sent (0)", "All Files (2)"])
        self.assertEqual(len(app.button), 0)
        self.assertEqual(len(app.text_area), 0)
        self.assertEqual(len(app.expander), 1)
        self.assertEqual(app.expander[0].label, "Total unique files: 2 — click to view list")
        self.assertFalse(app.expander[0].proto.expanded)
        self.assertEqual(len(app.expander[0].dataframe), 0)
        self.assertEqual(len(app.checkbox), 0)
        self.assertEqual(len(app.expander[0].selectbox), 0)
        self.assertEqual(len(app.selectbox), 0)
        self.assertEqual(len(app.text), 0)

    def test_delete_affects_only_authenticated_user_and_is_idempotent(self):
        case_id = workflow.route_uploaded_email(1, 1, 2)
        self.assertEqual(delete_from_my_mailbox(self.token, ["letter:1"]), 1)
        self.assertEqual(delete_from_my_mailbox(self.token, ["letter:1"]), 0)
        self.assertEqual(mailbox_lists(1)["sent"], [])
        self.assertEqual(len(mailbox_lists(1)["all"]), 1)
        self.assertEqual(len(mailbox_lists(2)["inbox"]), 1)
        with self.factory() as db:
            self.assertIsNotNone(db.get(Email, 1))
            self.assertIsNotNone(db.get(FileCase, case_id))
            self.assertEqual(db.query(MailboxDeletion).count(), 1)

    def test_invalid_session_or_inaccessible_record_is_rejected(self):
        with self.assertRaises(ValueError):
            delete_from_my_mailbox("invalid", ["letter:1"])
        with self.assertRaises(PermissionError):
            delete_from_my_mailbox(self.token, ["letter:1", "case:999"])
        self.assertEqual(len(mailbox_lists(1)["all"]), 2)

    def test_delete_button_updates_counts(self):
        from streamlit.testing.v1 import AppTest
        def screen():
            from unittest.mock import patch
            import streamlit as st
            from workflow_ui import render_file_tracking
            def select_first(rows, **kwargs):
                if not st.session_state.get("test_delete_sent"):
                    st.session_state["test_delete_sent"] = True
                    return {"action": "delete", "key": rows[0]["key"]}
                return None
            with patch("workflow_ui.pick_letter", side_effect=select_first):
                render_file_tracking(1)
        app = AppTest.from_function(screen)
        app.session_state["presence_token"] = self.token
        app.run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(len(app.selectbox), 0)
        self.assertEqual(len(app.checkbox), 0)
        self.assertEqual(len(app.button), 0)
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(app.tabs[2].label, "All Files (1)")

    def test_unknown_picker_key_does_not_open_a_letter(self):
        from streamlit.testing.v1 import AppTest
        def screen():
            from unittest.mock import patch
            from workflow_ui import render_file_tracking
            with patch("workflow_ui.pick_letter", return_value="letter:999"):
                render_file_tracking(1)
        app = AppTest.from_function(screen).run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(len(app.text), 0)
        self.assertEqual(len(app.button), 0)

    def test_all_three_lists_use_same_picker_and_open_below(self):
        workflow.route_uploaded_email(1, 2, 1)
        workflow.route_uploaded_email(2, 1, 2)
        from streamlit.testing.v1 import AppTest
        def screen():
            from unittest.mock import patch
            from workflow_ui import render_file_tracking
            def choose(rows, **kwargs):
                return rows[0]["key"]
            with patch("workflow_ui.pick_letter", side_effect=choose):
                render_file_tracking(1)
        app = AppTest.from_function(screen).run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(len(app.expander), 3)
        self.assertEqual(len(app.selectbox), 0)
        self.assertEqual(len(app.checkbox), 0)
        self.assertEqual(len(app.dataframe), 0)
        for tab in app.tabs:
            self.assertEqual(len(tab.text), 1)
            self.assertEqual(tab.text[0].value, "Please read this letter.")
            self.assertFalse(tab.expander[0].proto.expanded)
            self.assertEqual(len(tab.expander[0].text), 0)

    def test_explore_summarizes_only_selected_letter(self):
        from streamlit.testing.v1 import AppTest
        def screen():
            from unittest.mock import patch
            from explore_ui import render_explore
            with patch("explore_ui.pick_letter", return_value={"action": "summarize", "key": "letter:2"}):
                render_explore(lambda email_id: f"Summary for letter {email_id}")
        app = AppTest.from_function(screen)
        app.session_state["presence_token"] = self.token
        app.run(timeout=30)
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(app.text[0].value, "Summary for letter 2")
        self.assertEqual(len(app.selectbox), 0)
        self.assertEqual(len(app.expander[0].text_input), 1)

    def test_explore_send_event_is_not_repeated_on_rerun(self):
        from streamlit.testing.v1 import AppTest
        def screen():
            from unittest.mock import patch
            import streamlit as st
            from explore_ui import render_explore
            def send(*args):
                st.session_state["send_count"] = st.session_state.get("send_count", 0) + 1
                return [1], []
            with patch("explore_ui.pick_letter", return_value={"action": "send", "key": "letter:1", "recipient_id": 2, "event_id": "one-click"}), patch("explore_ui.distribute_saved_email", side_effect=send):
                render_explore(lambda _: "unused")
        app = AppTest.from_function(screen)
        app.session_state["presence_token"] = self.token
        app.run(timeout=30)
        app.run(timeout=30)
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(app.session_state["send_count"], 1)


if __name__ == "__main__":
    unittest.main()
