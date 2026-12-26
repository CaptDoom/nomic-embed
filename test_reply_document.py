import unittest
from io import BytesIO

from docx import Document

from reply_document import build_reply_docx


class ReplyDocumentTests(unittest.TestCase):
    def test_reply_docx_preserves_service_letter_structure(self):
        reply = """
        38 Inf Bde Sig Coy
        PIN-908038
        c/o 56 APO

        [TO BE PROVIDED] dt [TO BE PROVIDED]

        HQ 9 Inf Div Sig Regt
        PIN-917809
        c/o 56 APO

        GEN INSTRS OF INTER COY SPORTS

        1. Ref your letter No 1223/Sigs/Trg/25 dt 10 Apr 2026.

        2. The requested details are forwarded herewith.

        ([TO BE PROVIDED])
        [RANK]
        for Officer Commanding

        Encl: As above
        """
        generated = build_reply_docx(reply)
        document = Document(BytesIO(generated))
        text = "\n".join(paragraph.text for paragraph in document.paragraphs)

        self.assertIn("GEN INSTRS OF INTER COY SPORTS", text)
        self.assertIn("1. Ref your letter", text)
        self.assertIn("Encl: As above", text)
        self.assertGreater(len(generated), 1000)


if __name__ == "__main__":
    unittest.main()
