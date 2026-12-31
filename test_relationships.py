import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import database
import embeddings
from models import Base, Email, EmailBody, Relationship


class RelationshipTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.test_session = sessionmaker(bind=self.engine, autoflush=False)
        self.original_session_factory = database.SessionLocal
        database.SessionLocal = self.test_session

        session = self.test_session()
        target = Email(
            letter_no="1000/5/GS(Ops)",
            subject="Grant of medical advance",
            document_hash="a" * 64,
        )
        source = Email(
            letter_no="1001/5/GS(Ops)",
            subject="Inter company sports instructions",
            document_hash="b" * 64,
        )
        session.add_all([target, source])
        session.commit()
        self.target_id = target.email_id
        self.source_id = source.email_id
        session.close()

    def tearDown(self):
        database.SessionLocal = self.original_session_factory
        self.engine.dispose()

    def test_duplicate_reference_pairs_create_one_relationship(self):
        pairs = [
            (self.source_id, "1000/5/GS (Ops)"),
            (self.source_id, "1000 / 5 / GS(Ops)"),
        ]
        self.assertEqual(database.create_reference_relationships(pairs), 1)
        self.assertEqual(database.create_reference_relationships(pairs), 0)

        session = self.test_session()
        links = session.query(Relationship).all()
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].source_email_id, self.source_id)
        self.assertEqual(links[0].target_email_id, self.target_id)
        session.close()

    def test_reference_refresh_scans_only_bodies_that_can_mention_new_number(self):
        session = self.test_session()
        session.add_all([
            EmailBody(email_id=self.target_id, body="Unrelated text only"),
            EmailBody(email_id=self.source_id, body="Ref: 1000/5/GS(Ops) dated 1 Jan 2026"),
        ])
        session.commit()
        session.close()

        filtered = database.list_email_reference_texts(["1000/5/GS(Ops)"])
        self.assertEqual([item["email_id"] for item in filtered], [self.source_id])
        self.assertEqual(database.list_email_reference_texts(["9999/9/X"]), [])
        self.assertEqual(len(database.list_email_reference_texts()), 2)

    def test_subject_search_is_partial_and_case_insensitive(self):
        results = database.search_emails_by_subject("MEDICAL grant")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["email_id"], self.target_id)

    def test_embedding_query_can_select_only_incremental_ids(self):
        session = self.test_session()
        session.add_all([
            EmailBody(email_id=self.target_id, body="Target body"),
            EmailBody(email_id=self.source_id, body="Source body"),
        ])
        session.commit()
        session.close()

        records = embeddings.get_email_records([self.source_id])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0][0].email_id, self.source_id)


if __name__ == "__main__":
    unittest.main()
