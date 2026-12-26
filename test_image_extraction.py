import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from extractor import EmailExtractor


class ImageExtractionTests(unittest.TestCase):
    def test_orientation_preparation_and_watermark_filter(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "letter.jpg"
            Image.new("RGB", (30, 50), "white").save(path)
            with patch("pytesseract.image_to_osd", return_value={"rotate": 90}), \
                 patch("pytesseract.image_to_string", return_value="WATERMARK_PAGE\nAll sections must reply by Friday.") as ocr:
                text = EmailExtractor().read_image(path)
                self.assertEqual(text, "All sections must reply by Friday.")
                self.assertEqual(ocr.call_args.args[0].mode, "L")
                self.assertEqual(ocr.call_args.args[0].size, (50, 30))
                self.assertEqual(ocr.call_args.kwargs["config"], "--psm 3")


if __name__ == "__main__":
    unittest.main()
