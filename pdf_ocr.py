"""Create consistently named, machine-readable PDFs before ingestion."""

import re
import shutil
from io import BytesIO
from pathlib import Path


SEARCHABLE_SUFFIX = "_searchable"
TESSERACT_CANDIDATES = (
    Path(__file__).resolve().parent / "Tesseract-OCR" / "tesseract.exe",
    Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
    Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
)
WATERMARK_LINE_PATTERNS = (
    re.compile(r"^\s*WATERMARK[ _-]*PAGE(?:\s+HRS)?\s*$", re.I),
    # Some PDF reading orders join the audit time, account, IP and date.
    re.compile(r"^\s*\d{1,2}:\d{2}(?::\d{2})?\s*[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\s+(?:\d{1,3}\.){3}\d{1,3}\s*\d{0,4}[,\s]+[A-Z]{3}\s+\d{1,4}\s*$", re.I),
    re.compile(r"^\s*(?:\d{1,3}\.){3}\d{1,3}\s*$"),
    re.compile(
        r"^\s*\d{1,2}(?:\s+|-)[A-Z]{3}(?:\s+|-)\d{2,4}[,\s]+"
        r"\d{1,2}:\d{2}(?::\d{2})?\s*(?:HRS|AM|PM)?\s*$",
        re.I,
    ),
    re.compile(r"^\s*[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\s*$"),
)


def _safe_close(resource):
    """Close a native PDFium resource without failing completed OCR work."""
    if resource is None:
        return
    try:
        resource.close()
    except OSError:
        # Some Windows/PDFium combinations report a native cleanup error after
        # the page or bitmap has already been released. The rendered pixel copy
        # remains valid and processing can safely continue. PDFium's finalizer
        # stops before removing the weakref when its native close call raises,
        # so remove that stale tracker entry here as well.
        try:
            from pypdfium2.internal.bases import ObjectTracker

            weak_reference = getattr(resource, "_wref_to_self", None)
            if weak_reference is not None:
                ObjectTracker[type(resource)].discard(weak_reference)
                parent = getattr(resource, "parent", None)
                if parent is not None:
                    getattr(parent, "_kids", set()).discard(weak_reference)
            finalizer = getattr(resource, "_finalizer", None)
            if finalizer is not None and finalizer.alive:
                finalizer.detach()
            resource._finalizer = None
            resource.raw = None
        except (AttributeError, ImportError, TypeError):
            # Non-PDFium closeables used by tests or future renderers do not
            # necessarily expose tracker internals.
            pass


def _crop_to_text(image, padding=20):
    """Crop wide empty margins; Tesseract drops sparse header lines on A4 pages."""
    try:
        import numpy as np
    except ImportError:
        return image
    pixels = np.asarray(image.convert("L"), dtype=np.uint8) < 200
    rows = np.where(pixels.any(axis=1))[0]
    columns = np.where(pixels.any(axis=0))[0]
    if rows.size == 0 or columns.size == 0:
        return image
    box = (
        max(0, int(columns[0]) - padding),
        max(0, int(rows[0]) - padding),
        min(image.width, int(columns[-1]) + padding + 1),
        min(image.height, int(rows[-1]) + padding + 1),
    )
    if box[2] - box[0] < 40 or box[3] - box[1] < 40:
        return image
    return image.crop(box)


def _deskew(image):
    """Straighten small scan skew using horizontal projection sharpness."""
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        return image
    thumb = image.copy()
    thumb.thumbnail((700, 700))
    ink = np.asarray(thumb.convert("L"), dtype=np.uint8) < 160
    if ink.sum() < 100:
        return image
    best_angle, best_score = 0.0, -1.0
    source = Image.fromarray(np.where(ink, 0, 255).astype(np.uint8))
    for step in range(-8, 9):
        angle = step * 0.5
        rotated = np.asarray(
            source.rotate(angle, resample=Image.NEAREST, expand=False, fillcolor=255)
        ) < 128
        rows = rotated.sum(axis=1).astype(np.float64)
        score = float(np.square(rows).sum())
        if score > best_score:
            best_angle, best_score = angle, score
    if abs(best_angle) >= 0.1:
        image = image.rotate(best_angle, resample=Image.BICUBIC, expand=False, fillcolor=255)
    return image


def searchable_path(file_path):
    """Return the canonical output path without duplicating the suffix."""
    path = Path(file_path)
    if path.stem.lower().endswith(SEARCHABLE_SUFFIX):
        return path
    return path.with_name(f"{path.stem}{SEARCHABLE_SUFFIX}.pdf")


def is_pdf_encrypted(file_or_stream):
    """Return whether a PDF has an encryption dictionary."""
    from pypdf import PdfReader

    return PdfReader(file_or_stream).is_encrypted


def _decrypted_working_copy(source, destination):
    """Write an unlocked working copy when ``source`` is encrypted.

    Many office PDFs are encrypted only to restrict editing and open with an
    empty user password. PDFs protected with a real user password must be
    unlocked before upload.
    """
    from pypdf import PdfReader, PdfWriter
    from pypdf.errors import DependencyError

    try:
        reader = PdfReader(source)
        if not reader.is_encrypted:
            return Path(source)

        if not reader.decrypt(""):
            raise RuntimeError(
                f"{Path(source).name} requires an opening password. Remove the PDF "
                "password first, then upload the unlocked copy."
            )

        writer = PdfWriter()
        writer.clone_document_from_reader(reader)
        with Path(destination).open("wb") as output:
            writer.write(output)
        return Path(destination)
    except DependencyError as error:
        raise RuntimeError(
            "This PDF uses AES encryption. Install the PDF encryption dependency "
            "with: python -m pip install cryptography"
        ) from error


def strip_watermark_text(text):
    """Remove ASIGMA audit-watermark lines without touching letter content."""
    lines = []
    for line in (text or "").splitlines():
        compact = re.sub(r"\s+", " ", line).strip()
        if not compact:
            continue
        if any(pattern.fullmatch(compact) for pattern in WATERMARK_LINE_PATTERNS):
            continue
        lines.append(compact)
    return "\n".join(lines)


def _page_has_useful_text(text, minimum_characters=40):
    cleaned = strip_watermark_text(text)
    return (sum(character.isalnum() for character in cleaned) >= minimum_characters
            and len(set(re.findall(r"[^\W\d_]{2,}", cleaned.casefold()))) >= 4
            and cleaned.count("\ufffd") <= max(1, len(cleaned) // 100))


def direct_pdf_pages(file_path):
    """Read native text first; use pypdf when native extraction is unavailable/poor.

    No OCR or file writes occur here. Empty-password PDFs are supported, but an
    opening password is never bypassed.
    """
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError
    reader = PdfReader(file_path)
    if reader.is_encrypted and not reader.decrypt(""):
        raise RuntimeError("PDF requires an opening password. Upload an unlocked copy.")
    native = None
    try:
        import pymupdf
        with pymupdf.open(str(file_path)) as document:
            if document.needs_pass and not document.authenticate(""):
                raise RuntimeError("PDF requires an opening password. Upload an unlocked copy.")
            native = [page.get_text("text", sort=True) for page in document]
    except (ImportError, ValueError, RuntimeError):
        # The established parser is a safe fallback for unsupported PDF features.
        pass
    texts = []
    for index, page in enumerate(reader.pages):
        text = native[index] if native is not None and index < len(native) else ""
        # Legacy OCR overlays can extend outside the visible page; PyMuPDF clips
        # that text. Compare the second direct parser to avoid silently dropping it.
        try:
            alternative = page.extract_text() or ""
        except (PdfReadError, ValueError, KeyError, NotImplementedError):
            # One parser's unsupported font/content must not discard text from
            # the other parser. If neither works, this page will go through OCR.
            alternative = ""
        if ((_page_has_useful_text(alternative) and
             (not _page_has_useful_text(text) or
              len(strip_watermark_text(alternative)) > 1.15 * len(strip_watermark_text(text))))
                or (not _page_has_useful_text(text) and len(alternative) > len(text))):
            text = alternative
        texts.append(text)
    return texts


def pages_needing_ocr(file_path, texts=None):
    from pypdf import PdfReader
    texts = direct_pdf_pages(file_path) if texts is None else texts
    reader = PdfReader(file_path)
    if reader.is_encrypted and not reader.decrypt(""):
        raise RuntimeError("PDF requires an opening password. Upload an unlocked copy.")
    # Truly empty pages need no recognition. Keep them in the output unchanged.
    return [i for i, page in enumerate(reader.pages)
            if not _page_has_useful_text(texts[i]) and page.get_contents() is not None]


def _has_useful_text(file_path, minimum_characters=40):
    texts = direct_pdf_pages(file_path)
    return bool(texts) and not pages_needing_ocr(file_path, texts) and any(
        _page_has_useful_text(text, minimum_characters) for text in texts)


def _has_any_useful_text(file_path, minimum_characters=40):
    # Use the same readers as the initial check: a parser-specific failure must
    # not reject native text successfully recovered by the hybrid extractor.
    return _page_has_useful_text("\n".join(direct_pdf_pages(file_path)), minimum_characters)


def _contains_watermark_text(file_path):
    for text in direct_pdf_pages(file_path):
        for line in text.splitlines():
            compact = re.sub(r"\s+", " ", line).strip()
            if any(pattern.fullmatch(compact) for pattern in WATERMARK_LINE_PATTERNS):
                return True
    return False


def _ocr_pdf(source, destination, dpi=300, suppress_watermark=False):
    try:
        import pypdfium2 as pdfium
        import pytesseract
        from PIL import ImageEnhance, ImageOps
        from pypdf import PdfReader, PdfWriter
        from reportlab.pdfgen import canvas
    except ImportError as error:
        raise RuntimeError(
            "Scanned-PDF OCR dependencies are missing. Run: python -m pip install -r requirements.txt"
        ) from error

    installed_tesseract = next((path for path in TESSERACT_CANDIDATES if path.is_file()), None)
    if installed_tesseract:
        pytesseract.pytesseract.tesseract_cmd = str(installed_tesseract)

    common_words = {
        "the", "and", "to", "for", "from", "letter", "security", "audit",
        "reference", "details", "information", "party", "enclosed", "subject",
        "grant", "medical", "leave", "copy", "your", "with", "this",
    }

    def text_score(text):
        words = {word.lower().strip(".,:;()[]") for word in text.split()}
        alphanumeric_count = sum(character.isalnum() for character in text)
        watermark_penalty = sum(
            250
            for line in text.splitlines()
            if any(pattern.fullmatch(re.sub(r"\s+", " ", line).strip()) for pattern in WATERMARK_LINE_PATTERNS)
        )
        return alphanumeric_count + 100 * len(words & common_words) - watermark_penalty

    def prepare_image(image):
        image = ImageOps.exif_transpose(image)
        # No percentile clipping: on blurry scans it turns faint text edges into
        # harsh speckle that Tesseract then drops as noise.
        grayscale = ImageOps.autocontrast(ImageOps.grayscale(image))
        rotated_by_osd = False
        try:
            rotation = int(pytesseract.image_to_osd(grayscale, output_type=pytesseract.Output.DICT)["rotate"])
            if rotation:
                grayscale = grayscale.rotate(-rotation, expand=True, fillcolor=255)
                rotated_by_osd = True
        except pytesseract.TesseractError:
            # OSD can fail on very short pages; OCR can still read them.
            pass

        # Camera PDFs often store a sideways letter on a landscape page and do
        # not contain enough text for Tesseract OSD. Compare both directions
        # and retain the one with the stronger word-confidence score.
        if not rotated_by_osd and grayscale.width > grayscale.height * 1.15:
            candidates = [
                grayscale.rotate(-90, expand=True, fillcolor=255),
                grayscale.rotate(90, expand=True, fillcolor=255),
            ]

            def score(candidate):
                preview = candidate.copy()
                preview.thumbnail((1400, 1400))
                data = pytesseract.image_to_data(
                    preview, output_type=pytesseract.Output.DICT, config="--psm 6"
                )
                confidence_score = sum(
                    float(confidence)
                    for word, confidence in zip(data["text"], data["conf"])
                    if len("".join(character for character in word if character.isalnum())) >= 2
                    and float(confidence) > 0
                )
                common_words = {
                    "the", "and", "to", "for", "from", "letter", "security",
                    "audit", "you", "are", "requested", "action", "copy",
                    "information", "date", "subject", "with", "this", "your",
                }
                recognized = {word.lower().strip(".,:;()[]") for word in data["text"]}
                return confidence_score + 500 * len(recognized & common_words)

            grayscale = max(candidates, key=score)
        grayscale = _crop_to_text(grayscale)
        grayscale = _deskew(grayscale)
        plain = grayscale
        grayscale = ImageEnhance.Contrast(grayscale).enhance(1.6)
        enhanced = ImageEnhance.Sharpness(grayscale).enhance(1.5)

        # Uneven paper, skew and watermarks make one fixed preprocessing choice
        # unreliable. Always compare several candidates and keep the strongest
        # plausible administrative text. Keep unthresholded candidates so faint
        # letter text is not erased when a watermark is present.
        levels = (125, 140, 155) if suppress_watermark else (110, 130, 150)
        candidates = [plain, enhanced] + [
            enhanced.point(lambda pixel, level=level: 255 if pixel > level else 0)
            for level in levels
        ]
        results = [
            (candidate, pytesseract.image_to_string(candidate, config="--psm 6"))
            for candidate in candidates
        ]
        best = max(results, key=lambda result: text_score(result[1]))
        if suppress_watermark or not _page_has_useful_text(best[1]):
            for mode in (3, 11):
                results.append((enhanced, pytesseract.image_to_string(enhanced, config=f"--psm {mode}")))
            best = max(results, key=lambda result: text_score(result[1]))
        return best

    def invisible_text_overlay(width, height, text):
        stream = BytesIO()
        pdf = canvas.Canvas(stream, pagesize=(float(width), float(height)))
        text_object = pdf.beginText(5, float(height) - 6)
        text_object.setFont("Helvetica", 4)
        text_object.setLeading(4.5)
        text_object.setTextRenderMode(3)
        for line in text.splitlines():
            compact = re.sub(r"\s+", " ", line).strip()
            if compact:
                text_object.textLine(compact)
        pdf.drawText(text_object)
        pdf.save()
        stream.seek(0)
        return PdfReader(stream).pages[0]

    try:
        document = pdfium.PdfDocument(str(source))
        original_reader = PdfReader(source)
        needs_ocr = set(pages_needing_ocr(source))
        try:
            writer = PdfWriter()
            scale = dpi / 72
            for page_number in range(len(document)):
                if page_number not in needs_ocr:
                    writer.add_page(original_reader.pages[page_number])
                    continue
                page = document[page_number]
                bitmap = None
                try:
                    bitmap = page.render(scale=scale)
                    # Detach PIL pixels from PDFium before native bitmap/page
                    # handles are closed. This enforces bitmap -> page ->
                    # document cleanup order and avoids WinError 0xc000001d.
                    image = bitmap.to_pil().copy()
                finally:
                    _safe_close(bitmap)
                    _safe_close(page)
                _, recognized_text = prepare_image(image)
                original_page = original_reader.pages[page_number]
                overlay = invisible_text_overlay(
                    original_page.mediabox.width,
                    original_page.mediabox.height,
                    recognized_text,
                )
                original_page.merge_page(overlay)
                writer.add_page(original_page)
            with Path(destination).open("wb") as output:
                writer.write(output)
        finally:
            _safe_close(document)
    except pytesseract.TesseractNotFoundError as error:
        raise RuntimeError(
            "A scanned PDF was uploaded, but Tesseract OCR is not installed or is not on PATH. "
            "Install Tesseract OCR, restart the application, and upload the PDF again."
        ) from error


def make_pdf_searchable(file_path, remove_original=False):
    """Create ``*_searchable.pdf`` and return its path.

    PDFs that already contain useful selectable text are copied byte-for-byte.
    Only pages without usable native text are rendered and given an invisible
    OCR layer. Existing readable pages and page order are preserved.
    """
    source = Path(file_path)
    if source.suffix.lower() != ".pdf":
        raise ValueError(f"Not a PDF: {source}")
    if not source.is_file():
        raise FileNotFoundError(source)

    destination = searchable_path(source)
    temporary_destination = destination.with_name(f".{destination.name}.tmp")
    temporary_decrypted = destination.with_name(f".{destination.name}.decrypted.tmp.pdf")
    try:
        processing_source = _decrypted_working_copy(
            source,
            temporary_decrypted,
        )

        if destination == source and processing_source == source and _has_useful_text(source):
            return source

        if _has_useful_text(processing_source):
            shutil.copyfile(processing_source, temporary_destination)
        else:
            _ocr_pdf(
                processing_source,
                temporary_destination,
                suppress_watermark=_contains_watermark_text(processing_source),
            )

        if not _has_any_useful_text(temporary_destination):
            display_name = source.name.lstrip(".").replace(".uploading.pdf", ".pdf")
            raise RuntimeError(
                f"No reliable letter text could be extracted from {display_name} after direct extraction and OCR retries. "
                "Please check that the PDF pages contain clear, upright text and try a higher-quality scan. "
                "The original file on your computer has not been changed."
            )
        temporary_destination.replace(destination)
    finally:
        temporary_destination.unlink(missing_ok=True)
        temporary_decrypted.unlink(missing_ok=True)

    if remove_original and source != destination:
        source.unlink(missing_ok=True)
    return destination
