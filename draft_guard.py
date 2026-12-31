"""Build reply drafts so the model cannot alter references or add new specifics.

Code writes the addressee, subject and reference. The model writes only body
sentences, and any sentence carrying a detail absent from the source is dropped.
This cannot catch a false claim made in ordinary words: review every draft.
"""
import re

NUMBER = re.compile(r"\d+(?:st|nd|rd|th)?", re.I)
MONTH = re.compile(r"\b(?:jan|feb|mar(?!ch(?:ing)?\b)|apr|june?|july?|aug|sep|oct|nov|dec)[a-z]*\b", re.I)
EXTRA_BLOCK = re.compile(r"^(?:copy[ -]to|to|from|ref(?:erence)?|sub(?:ject)?|signature|encl(?:osures?)?)\b", re.I)
DECISION = re.compile(
    r"\b(approv\w*|sanction\w*|accept\w*|authori[sz]\w*|grant\w*|reject\w*|"
    r"den(?:y|ied|ies)|consent\w*|agree\w*|confirm\w*|nominat\w*|complet\w*|"
    r"compli(?:ed|es|ance)|issu(?:e|ed|es)|dispatch\w*|forward\w*|submit\w*)\b",
    re.I,
)
CLAIM = re.compile(r"\b(will be|shall be|has been|have been|is being|are being)\b", re.I)


NUMBERED = re.compile(r"^\s*\d+(?:\s*\.\s*\d+)*\s*[.)]?\s")
REF_LINE = re.compile(r"\b(?:ref(?:erence)?|letter\s+no|this\s+hq)\b", re.I)


def clean_sender(sender):
    """Return the originator block, or "" if the parser picked up body text."""
    parts = [p.strip() for p in (sender or "").split(",") if p.strip()]
    if any(NUMBERED.match(p) or REF_LINE.search(p) for p in parts):
        return ""
    return ", ".join(parts)


def _strip_numbering(text):
    return re.sub(r"(?m)^\s*\d+[.)]\s+", "", text or "")


def _problem(sentence, source):
    known = {n.lower() for n in NUMBER.findall(source)}
    if any(n.lower() not in known for n in NUMBER.findall(sentence)):
        return "new number"
    words = set(re.findall(r"[a-z]+", source.lower()))
    for month in MONTH.finditer(sentence):
        if month.group(0)[0].isupper() and month.group(0).lower() not in words:
            return "new date"
    # Decisions and completions must already be in the letter, in any wording.
    for claim in CLAIM.findall(sentence):
        if not all(word in words for word in claim.lower().split()):
            return "new decision"
    for word in DECISION.findall(sentence):
        root = word.lower()[:5]
        if not any(source_word.startswith(root) for source_word in words):
            return "new decision"
    # Capitalised words after the first are usually names, units or places.
    for name in re.findall(r"\b[A-Z][A-Za-z]+\b", sentence)[1:]:
        if name == "I":
            continue
        if name.lower() not in words and name.rstrip("s").lower() not in words:
            return "new name"
    return None


def filter_body(model_text, source):
    """Return (safe sentences, rejected sentences)."""
    source = _strip_numbering(source)
    kept, dropped = [], []
    for line in _strip_numbering(model_text).splitlines():
        line = line.strip().strip("*#- ")
        if not line:
            continue
        if EXTRA_BLOCK.match(line):
            dropped.append(line)
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            # Only code may cite letters; OCR-damaged numbers must not be copied.
            bad = REF_LINE.search(sentence) or _problem(sentence, source)
            (dropped if bad else kept).append(sentence)
    return kept, dropped


def assemble(details, sentences):
    """Fixed layout. Every header value is copied from the stored letter."""
    number = details.get("letter_no")
    number = None if number in (None, "", "Unknown") else number
    reference = "Reference your letter"
    if number:
        reference += f" No {number}"
    if details.get("date"):
        reference += f" dated {details['date']}"
    lines = []
    if details.get("sender"):
        lines += [part.strip() for part in details["sender"].split(",")] + [""]
    if details.get("subject"):
        lines += [details["subject"].upper(), ""]
    for index, text in enumerate([reference + "."] + sentences, 1):
        lines += [f"{index}. {text}", ""]
    return "\n".join(lines).strip()
