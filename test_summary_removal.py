"""Check the removed feature without touching the live database."""

import ast
from pathlib import Path
import unittest


class SummaryRemovalTests(unittest.TestCase):
    def test_summary_ui_and_generation_are_removed(self):
        root = Path(__file__).parent
        for name in ("ui.py", "ask.py", "reply_document.py"):
            with self.subTest(file=name):
                source = (root / name).read_text(encoding="utf-8-sig")
                ast.parse(source)
                for removed in ("generate_summary", "build_summary_docx",
                                "summary_download", "summary_mode"):
                    self.assertNotIn(removed, source)

    def test_upload_draft_and_question_actions_remain(self):
        source = (Path(__file__).parent / "ui.py").read_text(encoding="utf-8-sig")
        self.assertIn('"Create draft reply"', source)
        self.assertNotIn('"Ask Daak Assistant"', source)
        self.assertIn('"Summarise selected letter"', source)
        self.assertIn('"ai_summary": safe_letter_summary(document["email_id"])', source)
        self.assertIn("ingest_email_files(new_paths)", source)


if __name__ == "__main__":
    unittest.main()
