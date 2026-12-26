import unittest
from io import BytesIO
from docx import Document
from streamlit.testing.v1 import AppTest


def screen():
    import streamlit as st
    from draft_editor import render_draft_editor
    if "draft" not in st.session_state:
        st.session_state["draft"] = {"email_id": 1, "reply": "Original draft", "reply_download_name": "reply.docx"}
    render_draft_editor(st.session_state["draft"])


class DraftEditorTests(unittest.TestCase):
    def test_save_updates_word_and_survives_rerun(self):
        app = AppTest.from_function(screen).run()
        app.text_area[0].set_value("Subject: Updated reply\nPlease submit the report by Friday.")
        app.button[0].click().run()
        self.assertEqual(len(app.exception), 0)
        item = app.session_state["draft"]
        self.assertEqual(item["reply"], "Original draft")
        doc = Document(BytesIO(item["reply_docx"]))
        self.assertIn("Please submit the report by Friday.", '\n'.join(p.text for p in doc.paragraphs))
        app.run()
        self.assertEqual(app.text_area[0].value, item["edited_reply"])

    def test_empty_edit_does_not_replace_saved_draft(self):
        app = AppTest.from_function(screen).run()
        before = app.session_state["draft"]["reply_docx"]
        app.text_area[0].set_value("  ")
        app.button[0].click().run()
        self.assertEqual(len(app.warning), 1)
        self.assertEqual(app.session_state["draft"]["reply_docx"], before)


if __name__ == "__main__":
    unittest.main()
