import unittest
from unittest.mock import Mock, patch

import ask


class AssistantTests(unittest.TestCase):
    @patch("ask.requests.post")
    @patch("ask.retrieve")
    def test_question_answer_keeps_letter_sources(self, retrieve, post):
        matches = [{"metadata": {"letter_no": "100/Trg", "date": "16 Apr 2026"},
                    "document": "Training starts at 0900."}]
        retrieve.return_value = matches
        post.return_value.json.return_value = {"message": {"content": "Training starts at 0900."}}
        answer, sources = ask.generate_answer("When does training start?")
        self.assertIn("0900", answer)
        self.assertEqual(sources, matches)
        self.assertIn("100/Trg", post.call_args.kwargs["json"]["messages"][1]["content"])

    @patch("ask.requests.post")
    @patch("ask.retrieve", return_value=[])
    def test_no_matches_does_not_call_ai(self, retrieve, post):
        answer, sources = ask.generate_answer("Unknown letter?")
        self.assertEqual(sources, [])
        self.assertIn("No relevant letters", answer)
        post.assert_not_called()

    @patch("ask.requests.post")
    @patch("ask.get_email_details")
    def test_reply_keeps_reference_and_drops_invented_details(self, get_details, post):
        get_details.return_value = {
            "email_id": 9, "letter_no": "2002/2/G", "date": "12 Dec 2026",
            "subject": "Training exercise", "sender": "HQ 99 Sample Bde", "receiver": "All Units",
            "body": "1. Units will nominate teams for the training exercise by 20 Jan 2027.",
        }
        post.return_value.json.return_value = {"message": {"content": (
            "The requirement to nominate teams by 20 Jan 2027 is noted.\n"
            "1st Battalion Team will attend.\n"
            "Names will follow by 10 Jan 2027.\n"
            "Copy to: All Coys"
        )}}

        reply, source = ask.generate_reply_report(9)

        self.assertIn("No 2002/2/G dated 12 Dec 2026", reply)
        self.assertIn("is noted", reply)
        for invented in ("Battalion", "10 Jan", "Copy to"):
            self.assertNotIn(invented, reply)
        self.assertEqual(len(source["draft_warnings"]), 3)

    @patch("ask.requests.post")
    @patch("ask.get_email_details")
    def test_reply_drops_new_decisions_and_claims(self, get_details, post):
        get_details.return_value = {
            "email_id": 9, "letter_no": "2002/2/G", "date": "12 Dec 2026",
            "subject": "Training exercise", "sender": "HQ 99 Sample Bde", "receiver": "All Units",
            "body": "1. Units will nominate teams for the exercise by 20 Jan 2027.",
        }
        post.return_value.json.return_value = {"message": {"content": (
            "The requirement to nominate teams by 20 Jan 2027 is noted.\n"
            "The teams have been nominated for the exercise.\n"
            "The request is approved."
        )}}

        reply, source = ask.generate_reply_report(9)

        self.assertIn("is noted", reply)
        self.assertNotIn("have been nominated", reply)
        self.assertNotIn("is approved", reply)
        self.assertEqual(len(source["draft_warnings"]), 2)


if __name__ == "__main__":
    unittest.main()
