# Hybrid PDF extraction

PDF pages are read locally with PyMuPDF first. The existing pypdf reader also
checks completeness, including older invisible OCR overlays outside page bounds.
Watermark-only text and replacement-character corruption do not count as usable
letter text. Pages with fewer than 40 useful alphanumeric characters are sent to
the existing Tesseract pipeline; truly empty pages are retained without OCR.

Readable pages are copied unchanged into the searchable PDF. Only deficient
pages are rendered for recognition. Existing watermark suppression, rotation
handling and invisible text overlays remain in use. Original files are retained
unless the caller explicitly requests the existing remove_original behavior.

Both upload preparation and EmailExtractor.read_pdf use this path. Search,
metadata extraction and summaries receive the extracted text through the existing
pipeline. No cloud service or new AI model is used. Summary caching is unchanged.

This is a heuristic, not a guarantee of complete extraction. A page combining a
readable header with scanned body content may require manual review. Sparse pages
can trigger OCR unnecessarily. Check critical numbers and dates against the source.
Docling is not installed; layout-aware extraction can be evaluated separately.
