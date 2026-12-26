"""Build a Word reply draft in the compact service-letter format."""

import re
from io import BytesIO

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Mm, Pt


def _set_run_font(run, bold=False, underline=False):
    run.font.name = "Times New Roman"
    run._element.get_or_add_rPr().rFonts.set(qn("w:ascii"), "Times New Roman")
    run._element.get_or_add_rPr().rFonts.set(qn("w:hAnsi"), "Times New Roman")
    run.font.size = Pt(12)
    run.bold = bold
    run.underline = underline


def build_reply_docx(reply_text):
    """Return DOCX bytes while preserving the AI draft's line structure."""
    document = Document()
    section = document.sections[0]
    section.start_type = WD_SECTION.NEW_PAGE
    section.page_width = Mm(210)
    section.page_height = Mm(297)
    section.top_margin = Mm(20)
    section.bottom_margin = Mm(20)
    section.left_margin = Mm(22)
    section.right_margin = Mm(22)
    section.header_distance = Mm(10)
    section.footer_distance = Mm(10)

    normal = document.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal._element.rPr.rFonts.set(qn("w:ascii"), "Times New Roman")
    normal._element.rPr.rFonts.set(qn("w:hAnsi"), "Times New Roman")
    normal.font.size = Pt(12)
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(4)
    normal.paragraph_format.line_spacing = 1.0

    lines = (reply_text or "").replace("\r\n", "\n").split("\n")
    signature_mode = False
    for raw_line in lines:
        line = raw_line.rstrip()
        paragraph = document.add_paragraph()
        paragraph.paragraph_format.space_before = Pt(0)
        paragraph.paragraph_format.space_after = Pt(4)
        paragraph.paragraph_format.line_spacing = 1.0

        if not line.strip():
            paragraph.paragraph_format.space_after = Pt(6)
            continue

        compact = line.strip()
        letters = [character for character in compact if character.isalpha()]
        uppercase_ratio = (
            sum(character.isupper() for character in letters) / len(letters)
            if letters
            else 0
        )
        is_numbered_body = bool(re.match(r"^\d+(?:\.\d+)*[.)]?\s+", compact))
        is_subject = (
            uppercase_ratio >= 0.88
            and len(letters) >= 12
            and not re.match(r"^(?:PIN|COPY|ENCL|FROM|TO)\b", compact, re.I)
        )
        if re.match(r"^\([^)]{2,80}\)$", compact):
            signature_mode = True
        if re.match(r"^(?:Copy to|Encl|Encls)\b", compact, re.I):
            signature_mode = False

        if is_subject:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif signature_mode:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        elif is_numbered_body:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            paragraph.paragraph_format.left_indent = Mm(8)
            paragraph.paragraph_format.first_line_indent = Mm(-8)

        run = paragraph.add_run(compact)
        _set_run_font(run, bold=is_subject, underline=is_subject)

    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()
