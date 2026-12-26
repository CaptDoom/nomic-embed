"""Read supported email document formats and return their text."""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from docx import Document
from pdf_ocr import make_pdf_searchable, strip_watermark_text, TESSERACT_CANDIDATES, direct_pdf_pages, pages_needing_ocr


SUPPORTED_EXTENSIONS = {".docx", ".doc", ".pdf", ".jpg", ".jpeg"}


class EmailExtractor:
    def read_docx(self, file_path):
        document = Document(file_path)
        return "\n".join(paragraph.text for paragraph in document.paragraphs if paragraph.text.strip())

    def read_pdf(self, file_path):
        pages = direct_pdf_pages(file_path)
        if pages_needing_ocr(file_path, pages):
            # Also handle scanned PDFs opened outside the upload preparation path.
            searchable = make_pdf_searchable(file_path)
            pages = direct_pdf_pages(searchable)
        text = strip_watermark_text("\n".join(pages)).strip()
        if not text:
            raise RuntimeError("No selectable text was found in this PDF. Use OCR for a scanned PDF.")
        return text

    def read_image(self, file_path):
        try:
            import pytesseract
            from PIL import Image, ImageOps
        except ImportError as error:
            raise RuntimeError("JPEG OCR support is not installed. Run: python -m pip install -r requirements.txt") from error

        try:
            installed = next((path for path in TESSERACT_CANDIDATES if path.is_file()), None)
            if installed:
                pytesseract.pytesseract.tesseract_cmd = str(installed)
            with Image.open(file_path) as image:
                prepared = ImageOps.autocontrast(ImageOps.grayscale(ImageOps.exif_transpose(image)))
                try:
                    rotation = int(pytesseract.image_to_osd(prepared, output_type=pytesseract.Output.DICT)["rotate"])
                    if rotation:
                        prepared = prepared.rotate(-rotation, expand=True, fillcolor=255)
                except pytesseract.TesseractError:
                    pass
                text = strip_watermark_text(pytesseract.image_to_string(prepared, config="--psm 3")).strip()
        except pytesseract.TesseractNotFoundError as error:
            raise RuntimeError("Tesseract OCR is not installed or is not on PATH. Install Tesseract, then run this program again.") from error
        if not text:
            raise RuntimeError("No readable text was found in this JPEG.")
        return text

    def read_doc(self, file_path):
        """Convert a legacy .doc with LibreOffice, then read the text output."""
        soffice = shutil.which("soffice")
        if not soffice:
            raise RuntimeError("Legacy .doc support requires LibreOffice. Install it and ensure 'soffice' is on PATH.")

        with tempfile.TemporaryDirectory() as output_dir:
            result = subprocess.run(
                [soffice, "--headless", "--convert-to", "txt:Text", "--outdir", output_dir, file_path],
                capture_output=True,
                text=True,
                check=False,
            )
            converted_file = Path(output_dir, f"{Path(file_path).stem}.txt")
            if result.returncode != 0 or not converted_file.exists():
                raise RuntimeError(f"LibreOffice could not read this .doc file: {result.stderr.strip()}")
            return converted_file.read_text(encoding="utf-8", errors="replace").strip()

    def read_file(self, file_path):
        extension = Path(file_path).suffix.lower()
        readers = {
            ".docx": self.read_docx,
            ".doc": self.read_doc,
            ".pdf": self.read_pdf,
            ".jpg": self.read_image,
            ".jpeg": self.read_image,
        }
        return readers[extension](file_path)

    def read_all_emails(self, folder_path):
        emails = []
        os.makedirs(folder_path, exist_ok=True)

        # This also covers PDFs placed in the folder before the watcher starts.
        for candidate in sorted(Path(folder_path).glob("*.pdf")):
            if not candidate.stem.lower().endswith("_searchable"):
                try:
                    make_pdf_searchable(candidate, remove_original=True)
                except RuntimeError as error:
                    print(f"Skipped PDF preparation for {candidate.name}: {error}")

        for file_name in sorted(os.listdir(folder_path)):
            full_path = os.path.join(folder_path, file_name)
            if not os.path.isfile(full_path) or Path(file_name).suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            try:
                emails.append({
                    "filename": file_name,
                    "filepath": full_path,
                    "text": self.read_file(full_path),
                })
            except RuntimeError as error:
                print(f"Skipped {file_name}: {error}")

        return emails
