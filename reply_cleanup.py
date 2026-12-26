"""Remove drafting placeholders without inventing missing correspondence details."""
import re


def clean_reply(text):
    text = re.sub(r"\[?\bTO\s+BE\s+PROVIDED\b\]?", "", text, flags=re.I)
    headings = {"signature": "Signature", "copy to": "Copy to", "enclosure": "Enclosures", "enclosures": "Enclosures"}
    lines = []
    for line in text.splitlines():
        match = re.match(r"^\s*(signature|copy[ -]to|enclosures?)\s+(?:block)\s*:\s*(.*)$", line, re.I)
        if match:
            label = headings[match[1].lower().replace("-", " ")]
            line = f"{label}: {match[2]}".rstrip()
        lines.append(line.rstrip())
    result = []
    for index, line in enumerate(lines):
        if re.fullmatch(r"(?:Signature|Copy to|Enclosures):", line, re.I):
            following = next((s for s in lines[index+1:] if s.strip()), "")
            if not following or re.fullmatch(r"(?:Signature|Copy to|Enclosures):.*", following, re.I):
                continue
        result.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(result)).strip()
