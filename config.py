"""
Configuration File
Contains all regex patterns used by the Metadata Extractor.
"""

# ----------------------------------------------------
# SUBJECT PATTERNS
# ----------------------------------------------------

SUBJECT_PATTERNS = [

    r"SUBJECT\s*[:\-–]\s*(.+)",

    r"SUBJECT\s+(.+)",

]

# ----------------------------------------------------
# LETTER NUMBER PATTERNS
# ----------------------------------------------------

LETTER_PATTERNS = [

    r"LETTER\s*NO\.?\s*[:\-]?\s*([A-Z0-9/\-]+)",

    r"OUR\s*REF\.?\s*[:\-]?\s*([A-Z0-9/\-]+)",

    r"FILE\s*NO\.?\s*[:\-]?\s*([A-Z0-9/\-]+)",

]

# ----------------------------------------------------
# REFERENCE NUMBER PATTERNS
# ----------------------------------------------------

REFERENCE_PATTERNS = [

    r"REFER\s*LETTER\s*NO\.?\s*([A-Z0-9/\-]+)",

    r"YOUR\s*REF\.?\s*[:\-]?\s*([A-Z0-9/\-]+)",

    r"REFERENCE\s*NO\.?\s*[:\-]?\s*([A-Z0-9/\-]+)",

]

# ----------------------------------------------------
# DATE PATTERNS
# ----------------------------------------------------

DATE_PATTERNS = [

    r"\d{1,2}\s+[A-Z]{3}\s+\d{2}",

    r"\d{1,2}\s+[A-Z]{3}\s+\d{4}",

    r"\d{1,2}/\d{1,2}/\d{2,4}",

    r"\d{1,2}-\d{1,2}-\d{2,4}",

]