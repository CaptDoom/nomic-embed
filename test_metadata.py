import unittest

from metadata import MetadataExtractor
from database import letter_number_key


PHOTO2_OCR = """
Through ASIGMA
32 Inf Bde Sig Coy
PIN-908032
c/o 56 APO
408/20/Sigs/CS/2026 dt 09 Jul 2026
13 GARH RIF
24 RAJPUT
10 ASSAM
21 GARH RIF
235 Fd Wksp
EXTERNAL CYBER SECURITY AUDIT
1. Ref the fwg:-
1.1. HQ 32 Inf Bde letter No 0340/Cyber Security/GS (Int) dt 02 Jul 2026
1.2. Out letter No 408/20/Sigs/CS/2026 dt 02 Jul 2026.
2. You are requested to take necessary action.
"""

PHOTO6_OCR = """
21 GARH RIF (Adv Party)
PIN-910721
c/o 56 APO
2158/G 11 Jul 2026
HQ 32 Inf Bde (GS)
PIN-908032
c/o 56 APO
HQ 32 Inf Bde Sig Coy
PIN-908032
c/o 56 APO
EXTERNAL CYBER SECURITY AUDIT
1. Pl ref the fwg:-
1.1 HQ 32 Inf Bde letter No 0340/Cyber Security/GS (Int) dt 02 Jul 2026.
1.2 HQ 32 Inf Bde Sig Coy letter No 408/20/Sigs/CS/2026 dt 09 Jul 2026.
2. Details of computers held with adv party are enclosed.
"""


class MetadataTests(unittest.TestCase):
    def test_body_preserves_text_before_subject(self):
        lines = ["All sections must reply by 25 September.", "Subject: Training", "No payment is required."]
        self.assertEqual(MetadataExtractor._extract_body(lines, 1), "\n".join(lines))

    def setUp(self):
        self.parser = MetadataExtractor()

    def test_jssd_dated_header_and_unlabelled_title(self):
        result = self.parser.extract(PHOTO2_OCR)
        self.assertEqual(result["letter_no"], "408/20/Sigs/CS/2026")
        self.assertEqual(result["date"], "09 Jul 2026")
        self.assertEqual(result["subject"], "EXTERNAL CYBER SECURITY AUDIT")
        self.assertEqual(result["reference_nos"], ["0340/CyberSecurity/GS(Int)"])
        self.assertIn("32 Inf Bde Sig Coy", result["sender"])
        self.assertIn("13 GARH RIF", result["receiver"])

    def test_one_slash_letter_number_and_multiple_references(self):
        result = self.parser.extract(PHOTO6_OCR)
        self.assertEqual(result["letter_no"], "2158/G")
        self.assertEqual(result["date"], "11 Jul 2026")
        self.assertEqual(result["subject"], "EXTERNAL CYBER SECURITY AUDIT")
        self.assertEqual(
            result["reference_nos"],
            ["0340/CyberSecurity/GS(Int)", "408/20/Sigs/CS/2026"],
        )

    def test_ocr_repairs_missing_slash_and_does_not_use_addressee_as_title(self):
        text = """
        32 Inf Bde Sig Coy
        PIN-908032
        408/20/Sigs/CS/2026 dt 09 Jul 2026
        24 RAJPUT 10 ASSAM
        EXTERNAL CYBER SECURITY AUDIT
        1. Ref the fwg
        """
        result = self.parser.extract(text)
        self.assertEqual(result["subject"], "EXTERNAL CYBER SECURITY AUDIT")

        damaged = """
        21 GARH RIF (Adv Party)
        PIN-910721
        2158G _l\\__ Jul 2026
        HQ 32 Inf Bde (GS)
        EXTERNAL CYBER SECURITY AUDIT
        """
        result = self.parser.extract(damaged)
        self.assertEqual(result["letter_no"], "2158/G")
        self.assertEqual(result["date"], "Jul 2026")

    def test_letter_lookup_ignores_formatting_spaces(self):
        self.assertEqual(
            letter_number_key("1000/5/GS (Ops)"),
            letter_number_key("1000/5/GS(Ops)"),
        )

    def test_watermarked_header_with_damaged_day_keeps_primary_reference(self):
        text = """
        HQ 2 Corps (Sigs)
        PIN-908502
        12201A/Rev/Sigs 4(b)/Med attG Apr 2026
        List B
        GRANT OF 90% MEDICAL ADVANCE FOR ALL TREATMENT
        A copy of HQ 2 Corps letter No 1507/24/A2 dt 13 Apr 2026 is fwd.
        """
        result = self.parser.extract(text)
        self.assertEqual(result["letter_no"], "12201A/Rev/Sigs4(b)/Med")
        self.assertEqual(result["date"], "Apr 2026")
        self.assertEqual(result["reference_nos"], ["1507/24/A2"])

    def test_numbered_reference_list_is_not_sender_or_own_date(self):
        text = """
        HQ 99 Sample Bde
        PIN-900000
        c/o 56 APO
        1. Ref your letter No 1001/1/A dt 12 Dec 2026.
        2. This HQ letter No 7012/Q2 dt 23 Dec 2025.
        7012/101/Q2 12 Dec 2026
        All Units
        ATT OF VEHS FOR THE PD
        1. Move vehs by 20 Jan 2027.
        """
        result = self.parser.extract(text)
        self.assertEqual(result["letter_no"], "7012/101/Q2")
        self.assertEqual(result["date"], "12 Dec 2026")
        self.assertEqual(result["subject"], "ATT OF VEHS FOR THE PD")
        self.assertIn("HQ 99 Sample Bde", result["sender"])
        self.assertNotIn("Ref", result["sender"])

    def test_only_numbered_references_give_no_own_number_date_or_sender(self):
        text = """
        1 . Ref fwg, 1.1. This HQ letter No 7012/Q2 dt 23 Dec 2025.
        2. Another letter No 1234/5/Q dt 01 Jan 2026.
        """
        result = self.parser.extract(text)
        self.assertIsNone(result["letter_no"])
        self.assertIsNone(result["date"])
        self.assertIsNone(result["sender"])

    def test_scanner_contact_line_is_normalised(self):
        result = self.parser.extract("HQ 1 Inf Bde\nPIN-900001\nclo 56 APO\n100/2/A 01 Jan 2026\nSUBJECT")
        self.assertIn("c/o 56 APO", result["sender"])

    def test_grant_table_does_not_invent_primary_number_or_date(self):
        text = """
        ACG GRANT (38 IBSC)
        Fly Catcher Nos 01
        7 IDSR IV No IV/ACG/67
        drawing No GEARC-87/2 for dt 11/06/24
        CSD/QD GRANT
        """
        result = self.parser.extract(text)
        self.assertIsNone(result["letter_no"])
        self.assertIsNone(result["date"])
        self.assertEqual(result["subject"], "ACG GRANT (38 IBSC)")


if __name__ == "__main__":
    unittest.main()
