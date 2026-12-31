import unittest
import json
import tempfile
from pathlib import Path
from unittest.mock import patch, Mock
import requests
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import ai_summary
import database
from models import Base, Email, EmailBody, SummaryCache


class AISummaryTests(unittest.TestCase):
    @patch("ai_summary.requests.post")
    def test_extractive_repair_rejoins_action_and_ignores_ocr_noise(self, post):
        first, second = Mock(), Mock()
        first.json.return_value = {"message": {"content": "invalid"}}
        second.json.return_value = {"message": {"content": '{"id":0}'}}
        post.side_effect = [first, second]
        result = ai_summary.generate_ai_summary("D earn c octonal .\n4. You are requested to dispatch the individual\nat the earliest.")
        self.assertIn("dispatch the individual at the earliest", result)
        self.assertNotIn("octonal", result)

    def test_known_subject_excludes_opening_addresses(self):
        body = "Dte Gen of SigS (Sigs4)\nNON-COMPLIANCE OF POSTING ORDER: JCOs/OR\nDispatch the individual at the earliest."
        self.assertEqual(ai_summary.main_body_text(body, subject="NON-COMPLIANCE OF POSTING ORDER: JCOs/OR"), "Dispatch the individual at the earliest.")
    @patch("ai_summary.requests.post")
    def test_medium_letter_uses_one_pass(self, post):
        sentence = "Submit the training report by Friday."
        post.return_value.json.return_value = {"message": {"content": json.dumps({"crux": sentence, "crux_evidence": sentence})}}
        self.assertEqual(ai_summary.generate_ai_summary((sentence + ' ') * 240), sentence)
        self.assertEqual(post.call_count, 1)

    @patch("ai_summary.requests.post")
    def test_bad_quote_recovered_by_source_ids(self, post):
        first, second = Mock(), Mock()
        first.json.return_value = {"message": {"content": json.dumps({"points": [{"category": "Purpose", "quote": "An invented quotation which is not present."}]})}}
        second.json.return_value = {"message": {"content": '{"ids": [0]}'}}
        post.side_effect = [first, second]
        result = ai_summary._evidence_notes("Submit the training report by Friday.")
        self.assertIn("Submit the training report by Friday.", result)
        self.assertNotIn("invented", result)

    @patch("ai_summary.requests.post")
    def test_short_summary_validation_retries_once(self, post):
        first, second = Mock(), Mock()
        first.json.return_value = {"message": {"content": '{"crux":"Unsupported", "crux_evidence":"Invented"}'}}
        second.json.return_value = {"message": {"content": '{"id":0}'}}
        post.side_effect = [first, second]
        self.assertEqual(ai_summary.generate_ai_summary("Submit the report by Friday."), "AI-selected source excerpt: Submit the report by Friday.")
        self.assertEqual(post.call_count, 2)

    @patch("ai_summary.requests.post")
    def test_uses_small_model_and_preserves_all_long_text(self, post):
        post.return_value.json.return_value = {"message": {"content": json.dumps({"points": [{"category": "Important detail", "quote": "This is the first sentence."}]})}}
        body = "This is the first sentence. " * 900 + "LAST IMPORTANT DEADLINE"
        result = ai_summary._evidence_notes(body)
        self.assertGreater(post.call_count, 1)
        last = post.call_args.kwargs["json"]
        self.assertIn("LAST IMPORTANT DEADLINE", last["messages"][1]["content"])
        self.assertEqual(last["model"], "gemma3:1b")
        self.assertEqual(last["keep_alive"], "10m")
        self.assertIn("AI-selected", result)

    def test_unsupported_facts_are_rejected(self):
        source = "All sections must submit two names by 25 September 2026."
        good = {"points": [{"category": "Required action", "quote": source}]}
        self.assertIn(source, ai_summary.verify_points(json.dumps(good), source))
        fragment = {"points": [{"category": "Deadline", "quote": "by 25 September 2026"}]}
        self.assertIn(source, ai_summary.verify_points(json.dumps(fragment), source))
        good["points"][0]["quote"] = source.replace("25", "28")
        with self.assertRaisesRegex(RuntimeError, "could not be verified"):
            ai_summary.verify_points(json.dumps(good), source)

    @patch("ai_summary.requests.post")
    def test_exact_three_lines_original_recipient_and_deadline(self, post):
        body = "From: Training Office\nTo: All section heads\nSubmit two nominees by 25 September 2026."
        payload = dict(sender="Training Office", recipient="All section heads",
                       crux="Submit two nominees by 25 September 2026.",
                       sender_evidence="From: Training Office", recipient_evidence="To: All section heads",
                       crux_evidence="Submit two nominees by 25 September 2026.")
        post.return_value.json.return_value = {"message": {"content": json.dumps(payload)}}
        summary = ai_summary.generate_ai_summary(body, receiver="Different forwarding user")
        self.assertEqual(summary, "Submit two nominees by 25 September 2026.")
        sent_text = post.call_args.kwargs["json"]["messages"][1]["content"]
        self.assertNotIn("Training Office", sent_text)
        self.assertNotIn("Different forwarding user", sent_text)
        payload["sender_evidence"] = "Not identified"
        payload["recipient_evidence"] = ""
        payload["crux_evidence"] = '“submit two nominees by 25 September 2026.”'
        self.assertEqual(ai_summary._body_summary(payload, body), summary)
        payload["recipient"] = "Invented officer"
        self.assertNotIn("Invented officer", ai_summary._body_summary(payload, body))
        payload["crux"] = "Submit by 30 September 2026."
        with self.assertRaises(ValueError):
            ai_summary._body_summary(payload, body)

    @patch("ai_summary.requests.post")
    def test_errors_and_empty_input(self, post):
        self.assertIn("No readable main-body text", ai_summary.generate_ai_summary(""))

        post.assert_not_called()
        post.side_effect = requests.ConnectionError()
        with self.assertRaises(RuntimeError):
            ai_summary.generate_ai_summary("Letter body")
        post.side_effect = None
        post.return_value.json.return_value = {"message": {"content": "partial"}, "done_reason": "length"}
        with self.assertRaises(RuntimeError):
            ai_summary.generate_ai_summary("Letter body")

    def test_subject_boundary_removes_address_block(self):
        source = "HQ Office\nRoad 12\nPIN 123456\nTo: Unit\nSubject: Training\nSubmit names by Friday."
        self.assertEqual(ai_summary.main_body_text(source), "Submit names by Friday.")

    def test_cache_is_separate_from_extractive_and_invalidates(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine)
        with factory() as db:
            db.add(Email(email_id=1, letter_no="A/1", document_hash="a" * 64))
            db.add(EmailBody(email_id=1, body="Original text"))
            db.commit()
        with patch.object(database, "SessionLocal", factory), \
             patch.object(ai_summary, "generate_ai_summary", return_value="AI summary") as generate:
            self.assertEqual(ai_summary.summarise_letter(1), "AI summary")
            self.assertEqual(ai_summary.summarise_letter(1), "AI summary")
            self.assertEqual(generate.call_count, 1)
            with factory() as db:
                db.query(EmailBody).first().body = "Changed text"
                db.commit()
            ai_summary.summarise_letter(1)
            self.assertEqual(generate.call_count, 2)
            with patch.object(ai_summary, "SUMMARY_MODEL", "another-model"):
                ai_summary.summarise_letter(1)
            self.assertEqual(generate.call_count, 3)
        engine.dispose()

    def test_summary_reuses_stored_body_without_rereading_source(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "letter.pdf"
            path.write_bytes(b"source-placeholder")
            with factory() as db:
                db.add(Email(email_id=1, letter_no="A/1", document_hash="a"*64, source_filepath=str(path)))
                db.add(EmailBody(email_id=1, body="Stored letter body"))
                db.commit()
            with patch.object(database, "SessionLocal", factory), \
                 patch("extractor.EmailExtractor.read_file", return_value="Full header and all letter text") as read, \
                 patch.object(ai_summary, "generate_ai_summary", return_value="Checked summary") as generate:
                ai_summary.summarise_letter(1)
                self.assertEqual(generate.call_args.kwargs["body"], "Stored letter body")
                ai_summary.summarise_letter(1)
                self.assertEqual(generate.call_count, 1)
                read.assert_not_called()
        engine.dispose()


if __name__ == "__main__":
    unittest.main()
