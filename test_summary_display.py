import unittest
from unittest.mock import patch
from summary_display import summary_for_display, translate_hinglish


class SummaryDisplayTests(unittest.TestCase):
    @patch("summary_display.summarise_letter", return_value="Submit the report by Friday.")
    @patch("summary_display.get_email_details", return_value={"sender": "Training Office", "receiver": "Section Heads", "date": "25 Sep 2026", "to_user": "Different app recipient"})
    def test_english_original_correspondence(self, details, summary):
        self.assertEqual(summary_for_display(1), "From: Training Office\nTo: Section Heads\nDate: 25 Sep 2026\nSummary: Submit the report by Friday.")

    @patch("summary_display.translate_hinglish", return_value="Report Friday tak jama karein.")
    @patch("summary_display.summarise_letter", return_value="Submit the report by Friday.")
    @patch("summary_display.get_email_details", return_value={"sender": "Office", "receiver": None, "date": "Unknown"})
    def test_hinglish_and_missing_fields(self, details, summary, translate):
        result = summary_for_display(1, "Hinglish")
        self.assertIn("Kisne bheja: Office", result)
        self.assertIn("Kisko bheja: Not identified", result)
        self.assertIn("Letter ki date: Not identified", result)
        self.assertIn("Saar: Report Friday tak jama karein.", result)
        translate.assert_called_once_with(1, "Submit the report by Friday.")

    @patch("summary_display.requests.post")
    @patch("summary_display.get_session")
    def test_translation_rejects_changed_date(self, session, post):
        session.return_value.__enter__.return_value.query.return_value.filter_by.return_value.first.return_value = None
        post.return_value.json.return_value = {"message": {"content": '{"summary":"Report 26 September tak bhejein."}'}}
        with self.assertRaisesRegex(RuntimeError, "Select English"):
            translate_hinglish(1, "Submit the report by 25 September.")
