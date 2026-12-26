## Automatic Mail Management System

DOCX letter ingestion backed by SQLite, ready for a later offline embedding and
Ollama summary phase.

### Database schema

- `emails`: stable email identity, searchable metadata, and SHA-256 document hash
- `email_body`: full extracted body, kept separate from metadata
- `relationships`: ID-based `REFERS_TO` links between emails
- `attachments`: attachment filename and file path
- `processing_logs`: per-email processing outcomes
- `summary_cache`: reusable AI summaries keyed by email and model

Run `python app.py` to ingest letter documents from `emails/`. Supported
formats are DOCX, DOC, PDF, JPG, and JPEG. A document with the same SHA-256
hash is skipped even if it has been renamed.

Every uploaded PDF is automatically prepared before indexing and saved as
`<original-name>_searchable.pdf`. PDFs with selectable text are preserved;
image-only PDFs are rebuilt with an invisible OCR text layer. The inbox watcher
applies the same behavior to PDFs copied directly into the `emails/` folder.

Scanned PDF and JPEG processing requires the Tesseract OCR application installed
and available on your system PATH. Legacy DOC files need LibreOffice installed
and available as `soffice` on PATH.

### Local semantic search

Install and run Ollama with the `nomic-embed-text` model, then install the
Python requirements. Build the local vector index with `python embeddings.py`.
Search it with, for example, `python search.py "Where is the football venue?"`.

For grounded local AI answers, download the answer model with `ollama pull
llama3.2`, then run `python ask.py "Where is the football venue?"`. The answer
is generated only from the retrieved letter bodies and lists its source letters.

### Web interface

Install the requirements, then run `streamlit run ui.py`. The local browser
interface uploads supported letter documents, processes them, and answers
questions using the existing offline Ollama models.

### Automatic inbox processing

Run `python watcher.py` in a separate terminal to monitor the `emails/`
folder. New supported documents are automatically ingested and indexed. Press
`Ctrl+C` to stop the watcher.

### Download a saved letter

In the Streamlit app, open **Find original file**, enter an exact official
letter number such as `9099/gen/t`, then open the letter viewer. It displays
the original file where browser preview is supported and offers its original
DOCX, DOC, PDF, or image download. It also shows every letter in the connected
reference chain, with a separate original-file download for each letter.
