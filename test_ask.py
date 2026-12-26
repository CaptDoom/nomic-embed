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
    def test_reply_report_uses_placeholders_instead_of_inventing(self, get_details, post):
        get_details.return_value = {
            "email_id": 9,
            "letter_no": "200/Trg",
            "date": "16 Apr 2026",
            "subject": "Training details",
            "sender": "HQ",
            "receiver": "Unit",
            "body": "Forward the requested training details.",
        }
        response = Mock()
        response.json.return_value = {
            "message": {
                "content": "DRAFT REPLY\nReply: [TO BE PROVIDED]"
            }
        }
        post.return_value = response

        reply, source = ask.generate_reply_report(9)

        self.assertIn("DRAFT REPLY", reply)
        self.assertEqual(source["letter_no"], "200/Trg")
        system_text = post.call_args.kwargs["json"]["messages"][0]["content"]
        self.assertIn("[TO BE PROVIDED]", system_text)
        self.assertIn("Never invent", system_text)
        self.assertIn("mirror its correspondence format", system_text)


if __name__ == "__main__":
    unittest.main()
