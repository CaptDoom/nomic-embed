import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import app


class IncrementalIngestionTests(unittest.TestCase):
    @patch("app._ingest_extracted_documents")
    @patch("app.create_database")
    @patch("app.EmailExtractor")
    def test_only_supplied_file_is_read(self, extractor_class, _create_db, ingest):
        extractor = Mock()
        extractor.read_file.return_value = "Readable letter text"
        extractor_class.return_value = extractor
        ingest.return_value = {
            "emails_found": 1,
            "relationships_created": 0,
            "processed_documents": [],
        }

        with tempfile.TemporaryDirectory() as folder:
            selected = Path(folder, "selected.pdf")
            unrelated = Path(folder, "unrelated.pdf")
            selected.write_bytes(b"selected")
            unrelated.write_bytes(b"unrelated")

            app.ingest_email_files([selected])

            extractor.read_file.assert_called_once_with(str(selected.resolve()))
            extracted = ingest.call_args.args[0]
            self.assertEqual([item["filename"] for item in extracted], ["selected.pdf"])


if __name__ == "__main__":
    unittest.main()
