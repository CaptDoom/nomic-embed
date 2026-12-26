import unittest
from reply_cleanup import clean_reply


class ReplyCleanupTests(unittest.TestCase):
    def test_empty_blocks_removed(self):
        self.assertEqual(clean_reply("Reply body.\nSignature Block:\nTO BE PROVIDED\nCopy-to Block:\n[TO BE PROVIDED]\nEnclosure Block:\nTO BE PROVIDED"), "Reply body.")

    def test_actual_contents_preserved(self):
        self.assertEqual(clean_reply("Signature Block: John\nCopy-to Block: Office\nEnclosure Block: Report"), "Signature: John\nCopy to: Office\nEnclosures: Report")
