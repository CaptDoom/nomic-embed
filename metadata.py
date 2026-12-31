"""Extract JSSD-style service-letter metadata from OCR or document text."""

import re
from pdf_ocr import strip_watermark_text


MONTHS = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
DAY = r"(?:0?[1-9]|[12]\d|3[01])"
DATE_PATTERN = rf"{DAY}\s+{MONTHS}\s+\d{{2,4}}"
PARTIAL_DATE_PATTERN = rf"(?:{DAY}\s+)?{MONTHS}\s+\d{{4}}"
NUMERIC_DATE_PATTERN = r"(?:0?[1-9]|[12]\d|3[01])[-/.](?:0?[1-9]|1[0-2])[-/.]\d{2,4}"

# A service file reference normally contains at least one slash. Individual
# components may contain letters, numbers, spaces, hyphens and parentheses.
REFERENCE_VALUE = r"[A-Z0-9][A-Z0-9 ._()\-]*(?:\s*/\s*[A-Z0-9][A-Z0-9 ._()\-]*)+"


LIST_ITEM = re.compile(r"^\s*\d{1,2}(?:\.\d+)*\s*[.)]\s+")
REFERENCE_LINE = re.compile(
    r"^\s*(?:in\s+ref(?:erence)?\s+to|ref(?:erence)?\b|this\s+hq\s+letter\b|"
    r"letter\s+no\b|your\s+letter\b|your\s+ref\b)",
    re.I,
)
NOISE_LINE = re.compile(r"^(?:tele|tel|fax|e-?mail|through|secret|confidential|restricted|unclassified|by\s+(?:hand|post|sds))\b", re.I)


def _compact_line(value):
    return re.sub(r"\s+", " ", value).strip(" \t:;-_")


def _is_list_item(line):
    return bool(LIST_ITEM.match(line))


def _is_reference_line(line):
    """True for numbered lists and lines that quote another letter's reference."""
    stripped = LIST_ITEM.sub("", line, count=1)
    return bool(LIST_ITEM.match(line) or REFERENCE_LINE.match(stripped))


def _normalise_letter_number(value):
    value = re.sub(r"^(?:letter|file|our\s+ref(?:erence)?)\s*(?:no\.?)?\s*[:\-]?\s*", "", value, flags=re.I)
    value = re.sub(r"^[a-z]{1,5}\s*(?=\d{3,})", "", value)
    value = re.sub(r"\s*([/\-])\s*", r"\1", value)
    value = re.sub(r"\s+", "", value).strip(".,:;-_")
    lowered = value.casefold()
    if "letterno" in lowered:
        value = value[lowered.rfind("letterno") + len("letterno"):]
    # Typical OCR loss for a short reference such as 2158/G -> 2158G.
    if "/" not in value and re.fullmatch(r"\d{3,}[A-Za-z]{1,3}", value):
        value = re.sub(r"^(\d+)([A-Za-z]+)$", r"\1/\2", value)
    return value


def _looks_like_title(line):
    letters = [character for character in line if character.isalpha()]
    if len(letters) < 8:
        return False
    uppercase_ratio = sum(character.isupper() for character in letters) / len(letters)
    words = re.findall(r"[A-Za-z]+", line)
    excluded = {
        "SECRET", "CONFIDENTIAL", "RESTRICTED", "UNCLASSIFIED", "COPY",
        "FROM", "TO", "PIN", "APO", "HQ", "TELE", "FAX", "EMAIL",
    }
    return uppercase_ratio >= 0.82 and 2 <= len(words) <= 18 and not set(words).issubset(excluded)


class MetadataExtractor:
    """Parse the field order defined by JSSD Appendix E, with OCR fallbacks."""

    def extract_references(self, text, own_letter_number=None):
        """Extract referenced letter numbers from already-stored body text."""
        return self._extract_references(text or "", own_letter_number)

    def extract(self, text):
        text = strip_watermark_text(text)
        lines = [_compact_line(line) for line in text.splitlines()]
        lines = [line for line in lines if line]
        joined = "\n".join(lines)

        letter_no, letter_index = self._extract_letter_number(lines)
        subject, subject_index = self._extract_subject(lines, letter_index)
        reference_nos = self._extract_references(joined, letter_no)

        return {
            "subject": subject,
            "letter_no": letter_no,
            "reference_no": reference_nos[0] if reference_nos else None,
            "reference_nos": reference_nos,
            "date": self._extract_date(lines, letter_index),
            "sender": self._extract_sender(lines, letter_index),
            "receiver": self._extract_receiver(lines, letter_index, subject_index),
            "body": self._extract_body(lines, subject_index),
        }

    @staticmethod
    def _extract_letter_number(lines):
        # A grant/list heading at the very start denotes an enclosure/table,
        # not a service-letter header. Its rows contain many unrelated refs.
        for index, line in enumerate(lines[:10]):
            if re.search(r"\b(?:ACG|CSD\s*/?\s*QD|SWSG)\s+GRANT\b", line, re.I):
                if not any(re.search(r"\bPIN\s*[-:]?\s*\d+", prior, re.I) for prior in lines[:index]):
                    return None, None

        for index, line in enumerate(lines):
            explicit_case = re.search(
                rf"\bFILE\s*/?\s*CASE\s+NO\.?\s*[:\-]?\s*({REFERENCE_VALUE})",
                line,
                re.I,
            )
            if explicit_case:
                return _normalise_letter_number(explicit_case.group(1)), index

        labelled = re.compile(rf"^\s*(?:letter|file)\s*(?:number|no\.?)?\s*[:\-]?\s*({REFERENCE_VALUE})", re.I)

        # Prefer the first unreferenced header value before `dt`, even when OCR
        # damages the handwritten day that follows it.
        for index, line in enumerate(lines[:20]):
            if _is_list_item(line) or re.search(r"\b(?:ref|reference|letter\s+no)\b", line, re.I):
                continue
            dt_marker = re.search(r"\b(?:dt|dated|date)\b", line, re.I)
            if dt_marker and "/" in line[:dt_marker.start()]:
                matches = re.findall(REFERENCE_VALUE, line[:dt_marker.start()], re.I)
                if matches:
                    return _normalise_letter_number(matches[-1]), index

        # Check damaged/partial dates before later perfectly readable dates.
        # Otherwise an attachment on page two can win over the primary header.
        for index, line in enumerate(lines[:35]):
            if _is_list_item(line):
                continue
            partial_date = re.search(rf"(?<!\d){PARTIAL_DATE_PATTERN}", line, re.I)
            if not partial_date or re.search(r"\b(?:ref|reference|letter\s+no)\b", line, re.I):
                continue
            prefix = line[:partial_date.start()].strip()
            if "/" in prefix:
                # Handwritten day digits and the printed `dt` marker are often
                # distorted by stamps/watermarks (for example: "attG Apr").
                prefix = re.sub(r"\s+a?t?t?[gq]\s*$", "", prefix, flags=re.I)
                matches = re.findall(REFERENCE_VALUE, prefix, re.I)
                if matches:
                    return _normalise_letter_number(matches[-1]), index
            first_token = re.match(r"[A-Z0-9]+", prefix, re.I)
            if first_token and re.fullmatch(r"\d{3,}[A-Z]{1,3}", first_token.group(0), re.I):
                return _normalise_letter_number(first_token.group(0)), index

        for index, line in enumerate(lines[:35]):
            if _is_list_item(line) or re.search(r"\bref(?:erence)?\b", line, re.I):
                continue
            date_match = re.search(rf"(?<!\d){DATE_PATTERN}", line, re.I)
            if date_match:
                prefix = line[:date_match.start()]
                if "/" in prefix and not re.search(r"\b(?:ref|reference|letter\s+no)\b", prefix, re.I):
                    prefix = re.sub(r"\b(?:dt|dated|date)\.?\s*[:\-]?\s*$", "", prefix, flags=re.I)
                    prefix = re.sub(r"^\s*\d+[.)]\s*", "", prefix)
                    matches = re.findall(REFERENCE_VALUE, prefix, re.I)
                    return _normalise_letter_number(matches[-1] if matches else prefix), index

            match = labelled.search(line)
            if match:
                return _normalise_letter_number(match.group(1)), index

        # Do not accept an arbitrary slash-containing value. Tables and
        # enclosures contain many item/reference numbers that are not the
        # document's own letter number.
        return None, None

    @staticmethod
    def _extract_subject(lines, letter_index):
        if letter_index is None:
            for index, line in enumerate(lines[:10]):
                table_title = re.search(
                    r"\b((?:ACG|CSD\s*/?\s*QD|SWSG)\s+GRANT(?:\s*\([^)]*\))?)",
                    line,
                    re.I,
                )
                if table_title:
                    return table_title.group(1).strip(), index
            if lines and _looks_like_title(lines[0]):
                return lines[0].strip(" :-"), 0

        for index, line in enumerate(lines[:45]):
            match = re.search(r"\b(?:subject|subj)\s*[:\-–]\s*(.+)", line, re.I)
            if match:
                return match.group(1).strip(), index

        for index, line in enumerate(lines[:45]):
            message_title = re.match(r"^\s*([A-Z][A-Z ]{3,60}?)\s*\(\.\)", line)
            if message_title:
                return message_title.group(1).strip(), index

        start = (letter_index + 1) if letter_index is not None else 0
        candidates = []
        subject_terms = {"SUBJECT", "EXTERNAL", "INTERNAL", "SECURITY", "AUDIT", "TRAINING", "CONFERENCE", "MEETING", "POLICY", "INSTRUCTIONS", "GRANT", "MEDICAL", "LEAVE", "SPORTS", "LIFE", "GUARD"}
        for index in range(start, min(len(lines), start + 25)):
            line = lines[index]
            if _looks_like_title(line):
                words = set(re.findall(r"[A-Z]+", line.upper()))
                score = len(line) + 100 * len(words & subject_terms) - 50 * bool(re.search(r"\d", line)) - (2 * index)
                title = re.sub(r"^[a-z]\s+(?=[A-Z])", "", line.strip(" :-"))
                candidates.append((score, title, index))
        if candidates:
            _, title, index = max(candidates)
            return title, index
        # OCR can place copy-to addresses before the heading and misidentify a
        # later reference as the letter number. Recover an explicit uppercase
        # heading before the numbered body instead of returning no subject.
        for index, line in enumerate(lines[:45]):
            if re.match(r"^1\.\s", line):
                break
            if _looks_like_title(line) and ":" in line:
                return line.strip(" :-"), index
        return None, None

    @staticmethod
    def _extract_date(lines, letter_index):
        if letter_index is not None:
            match = re.search(rf"(?<!\d){DATE_PATTERN}", lines[letter_index], re.I)
            if match:
                return match.group(0)
            partial = re.search(rf"(?<!\d){PARTIAL_DATE_PATTERN}", lines[letter_index], re.I)
            if partial:
                return partial.group(0)
        for line in lines[:60]:
            numeric = re.search(rf"\bdate\s*[:\-]?\s*({NUMERIC_DATE_PATTERN})", line, re.I)
            if numeric:
                return numeric.group(1)
        if letter_index is not None:
            # A later `dt` is normally a referenced letter's date. If the
            # primary header date is unreadable, returning no date is safer
            # than assigning an attachment/reference date to this document.
            return None
        return None

    @staticmethod
    def _extract_references(text, own_letter_number):
        patterns = [
            rf"(?:letter|ltr)\s*(?:no\.?)?\s*[:\-]?\s*({REFERENCE_VALUE}?)(?=\s+(?:dt|dated)\b)",
            rf"(?:ref(?:erence)?|your\s+ref)\s*(?:letter)?\s*(?:no\.?)?\s*[:\-]?\s*({REFERENCE_VALUE}?)(?=\s+(?:dt|dated|\n|$))",
        ]
        found = []
        for pattern in patterns:
            for match in re.finditer(pattern, text, re.I):
                number = _normalise_letter_number(match.group(1))
                if number and number.lower() != (own_letter_number or "").lower() and number not in found:
                    found.append(number)
        return found

    @staticmethod
    def _extract_sender(lines, letter_index):
        if letter_index is None:
            return None
        # The sender block sits above the letter number. Numbered reference
        # lists and quoted references must never be accepted as the sender.
        candidates = []
        for line in lines[:letter_index]:
            if _is_list_item(line) or REFERENCE_LINE.match(line):
                if candidates:
                    break
                continue
            if NOISE_LINE.match(line):
                continue
            candidates.append(line)
        sender = ", ".join(candidates[-4:]) or None
        if sender:
            # Common OCR confusion in the scanner's contact block.
            sender = re.sub(r"\b(?:c[l1i]o|cio)\s+(\d{2,3}\s*APO)\b", r"c/o \1", sender, flags=re.I)
        return sender

    @staticmethod
    def _extract_receiver(lines, letter_index, subject_index):
        if letter_index is None or subject_index is None or subject_index <= letter_index:
            return None
        candidates = lines[letter_index + 1:subject_index]
        candidates = [line for line in candidates if not _looks_like_title(line)]
        return ", ".join(candidates) or None

    @staticmethod
    def _extract_body(lines, subject_index):
        # Retain the whole letter: subject detection is heuristic and headers
        # can contain addressees, references and instructions needed by summaries.
        return "\n".join(lines).strip()
