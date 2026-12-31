## Automatic Mail Management System

Offline letter management for an office. It reads DOCX, DOC, PDF and image
letters, stores them in SQLite, and uses local Ollama models for summaries,
semantic search and reply drafts. It does not use cloud APIs or send telemetry.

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

### Accounts and access

Public registration always creates a normal `USER` account. It never creates
an Admin. The first Super Admin is made only by the local owner with the setup
script:

```
set DAAK_SETUP_TOKEN=<at-least-8-random-characters>
python tools/provision_super_admin.py <username> <password>
```

The script works only when no Admin or Super Admin exists. Backend actions
check the active account in the database. Recipients must be active and in the
actor's office. Legacy records have no office owner yet; they stay hidden from
normal users until an office migration is done.

### Triage, drafts and sending

Triage suggests one or more branches for a letter. A user confirms the branch
before anything is sent. Sending to several recipients is atomic: all drafts
and actions are attached, or none are. Drafts are checked for unsafe claims
and decisions before they are shown. A human must confirm before any send.

### Performance

Draft and summary reuse the stored letter body. They do not re-read the source
file or run OCR again. Triage classifies the letter when the page opens; the
AI draft is made only on request. Related letters load only linked rows, and
reference refresh scans only new letter numbers. Run `python tools/profile_efficiency.py`
to measure these paths on dummy data.

### Tests

Run the test suite from the project folder:

```
.venv/Scripts/python.exe -m unittest discover -p "test_*.py"
```

The plain functions in `test_dak_router.py` are not found by unittest. Run them
with a small Python loop, or check them in a browser.

### Download a saved letter

In the Streamlit app, open **Find original file**, enter an exact official
letter number such as `9099/gen/t`, then open the letter viewer. It displays
the original file where browser preview is supported and offers its original
DOCX, DOC, PDF, or image download. It also shows every letter in the connected
reference chain, with a separate original-file download for each letter.
