import tempfile
import unittest
import weakref
from unittest.mock import patch
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from pdf_ocr import (
    _safe_close,
    _page_has_useful_text,
    make_pdf_searchable,
    searchable_path,
    strip_watermark_text,
    direct_pdf_pages,
    pages_needing_ocr,
    _has_any_useful_text,
)


def write_text_pdf(path):
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})
    })
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 72 720 Td (This PDF contains enough searchable letter text for ingestion.) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    with path.open("wb") as output:
        writer.write(output)


class PdfOcrTests(unittest.TestCase):
    def test_joined_watermark_is_not_usable_letter_text(self):
        from metadata import MetadataExtractor
        text = "WATERMARK_PAGE Hrs\n19:43ADJT_9IDSR 134.67.1.17426, Apr 13\n" * 2
        self.assertEqual(strip_watermark_text(text), "")
        self.assertFalse(_page_has_useful_text(text))
        self.assertIsNone(MetadataExtractor().extract(text)["subject"])
        actual = text + "Subject: Swimming Pool Duty\nPlease nominate a lifeguard for swimming pool duty by Friday."
        self.assertIn("nominate a lifeguard", strip_watermark_text(actual))
        self.assertEqual(MetadataExtractor().extract(actual)["subject"], "Swimming Pool Duty")
    def test_final_validation_uses_hybrid_text_not_only_pypdf(self):
        text = "Please submit the required training report to the office by Friday."
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "native.pdf")
            writer = PdfWriter()
            writer.add_blank_page(width=612, height=792)
            with source.open("wb") as output:
                writer.write(output)
            with patch("pdf_ocr.direct_pdf_pages", return_value=[text]), patch("pdf_ocr._ocr_pdf") as ocr:
                self.assertTrue(_has_any_useful_text(source))
                result = make_pdf_searchable(source)
                self.assertTrue(result.is_file())
                ocr.assert_not_called()

    def test_pypdf_text_error_keeps_pymupdf_text(self):
        from pypdf._page import PageObject
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "native.pdf")
            write_text_pdf(source)
            with patch.object(PageObject, "extract_text", side_effect=ValueError("Unsupported font")):
                self.assertIn("searchable letter text", direct_pdf_pages(source)[0])

    def test_watermark_ocr_keeps_unfiltered_candidate(self):
        import pdf_ocr
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "watermark.pdf")
            output = Path(folder, "out.pdf")
            write_text_pdf(source)
            calls = []
            text = "Please submit the required training report to the office by Friday."
            def recognize(image, config):
                calls.append(config)
                # Simulate faint text readable only before thresholding.
                return text if len(calls) == 1 else ""
            with patch("pdf_ocr.pages_needing_ocr", return_value=[0]), \
                 patch("pytesseract.image_to_osd", return_value={"rotate": 0}), \
                 patch("pytesseract.image_to_string", side_effect=recognize):
                pdf_ocr._ocr_pdf(source, output, suppress_watermark=True)
            self.assertIn("training report", "\n".join(direct_pdf_pages(output)))
            # Plain, enhanced, three thresholds, then the two psm fallbacks
            # used for watermark pages.
            self.assertEqual(len(calls), 7)

    def test_readable_pdf_uses_direct_extraction_without_ocr(self):
        from extractor import EmailExtractor
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "native.pdf")
            write_text_pdf(path)
            with patch("pdf_ocr._ocr_pdf") as ocr:
                self.assertIn("searchable letter text", EmailExtractor().read_pdf(path))
                make_pdf_searchable(path)
                ocr.assert_not_called()

    def test_mixed_pdf_only_renders_unreadable_page(self):
        import pypdfium2 as pdfium
        with tempfile.TemporaryDirectory() as folder:
            native = Path(folder, "native.pdf")
            source = Path(folder, "mixed.pdf")
            write_text_pdf(native)
            writer = PdfWriter()
            writer.add_page(PdfReader(native).pages[0])
            page = writer.add_blank_page(width=612, height=792)
            stream = DecodedStreamObject()
            stream.set_data(b"0 0 100 100 re f")
            page[NameObject("/Contents")] = writer._add_object(stream)
            writer.add_blank_page(width=612, height=792)
            with source.open("wb") as output:
                writer.write(output)
            self.assertEqual(pages_needing_ocr(source), [1])
            original_render = pdfium.PdfPage.render
            recognized = "Please submit the required training report to the office by Friday."
            with patch.object(pdfium.PdfPage, "render", autospec=True, side_effect=original_render) as render, \
                 patch("pytesseract.image_to_osd", return_value={"rotate": 0}), \
                 patch("pytesseract.image_to_string", return_value=recognized):
                result = make_pdf_searchable(source)
                self.assertEqual(render.call_count, 1)
            pages = direct_pdf_pages(result)
            self.assertEqual(len(pages), 3)
            self.assertIn("searchable letter text", pages[0])
            self.assertEqual(pages[0].count("searchable letter text"), 1)
            self.assertIn("training report", pages[1])
            self.assertFalse(pages[2].strip())
            self.assertTrue(source.exists())
            with patch("pdf_ocr._ocr_pdf") as ocr:
                make_pdf_searchable(result)
                ocr.assert_not_called()

    def test_native_cleanup_error_does_not_abort_processing(self):
        class BrokenNativeResource:
            def __init__(self):
                self.raw = object()
                self.parent = None
                self._finalizer = None
                self._wref_to_self = weakref.ref(self)

            def close(self):
                raise OSError(-1073741795, "Windows Error 0xc000001d")

        from pypdfium2.internal.bases import ObjectTracker

        resource = BrokenNativeResource()
        ObjectTracker[type(resource)].add(resource._wref_to_self)
        _safe_close(resource)
        self.assertNotIn(resource._wref_to_self, ObjectTracker[type(resource)])
        self.assertIsNone(resource.raw)

    def test_searchable_suffix_is_idempotent(self):
        self.assertEqual(searchable_path("letter.pdf").name, "letter_searchable.pdf")
        self.assertEqual(searchable_path("letter_searchable.pdf").name, "letter_searchable.pdf")

    def test_text_pdf_is_renamed_and_remains_extractable(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "letter.pdf")
            write_text_pdf(source)
            destination = make_pdf_searchable(source, remove_original=True)
            self.assertEqual(destination.name, "letter_searchable.pdf")
            self.assertFalse(source.exists())
            extracted = PdfReader(destination).pages[0].extract_text()
            self.assertIn("searchable letter text", extracted)

    def test_asigma_watermark_does_not_count_as_letter_text(self):
        watermark = """
        WATERMARK_PAGE
        ADJT_9IDSR
        134.67.1.174
        16 Apr 26, 11:41 Hrs
        """
        self.assertFalse(_page_has_useful_text(watermark))
        self.assertEqual(strip_watermark_text(watermark), "")

        actual_letter = watermark + "\nEXTERNAL CYBER SECURITY AUDIT\nPlease refer to the previous letter for action."
        cleaned = strip_watermark_text(actual_letter)
        self.assertNotIn("134.67.1.174", cleaned)
        self.assertIn("EXTERNAL CYBER SECURITY AUDIT", cleaned)
        self.assertTrue(_page_has_useful_text(actual_letter))

    def test_empty_password_encryption_is_opened_automatically(self):
        with tempfile.TemporaryDirectory() as folder:
            plain = Path(folder, "plain.pdf")
            encrypted = Path(folder, "restricted.pdf")
            write_text_pdf(plain)

            reader = PdfReader(plain)
            writer = PdfWriter()
            writer.append_pages_from_reader(reader)
            writer.encrypt(user_password="", owner_password="owner-password")
            with encrypted.open("wb") as output:
                writer.write(output)

            destination = make_pdf_searchable(encrypted)
            final_reader = PdfReader(destination)
            self.assertFalse(final_reader.is_encrypted)
            self.assertIn(
                "searchable letter text",
                final_reader.pages[0].extract_text(),
            )

    def test_real_pdf_password_requests_an_unlocked_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            plain = Path(folder, "plain.pdf")
            encrypted = Path(folder, "secret.pdf")
            write_text_pdf(plain)

            reader = PdfReader(plain)
            writer = PdfWriter()
            writer.append_pages_from_reader(reader)
            writer.encrypt(
                user_password="correct-password",
                algorithm="AES-256",
            )
            with encrypted.open("wb") as output:
                writer.write(output)

            with self.assertRaisesRegex(RuntimeError, "unlocked copy"):
                make_pdf_searchable(encrypted)


if __name__ == "__main__":
    unittest.main()
