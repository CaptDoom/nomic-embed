# Local AI summaries

## Upload and reliability update

Selecting upload files starts processing automatically. A status panel appears before
saving/OCR and reports extraction, indexing and summarization. Results are retained
in session state instead of calling the summary model again on every screen refresh.
The Actions for uploaded letters heading is removed; sending follows the summaries.

Body text up to 16,000 UTF-8 bytes uses one summary request. Larger letters use
source-checked chunk notes. Failed chunk quotations can be recovered by asking AI
for numbered source passage IDs. A failed final summary receives one extractive
repair attempt: AI selects a short source passage by ID and the program copies it
without rewriting it, labelled "AI-selected source excerpt". Selection may omit
important context and is not guaranteed to be a complete summary. Connection and
timeout errors are reported separately; they do not delete the saved letter.

## Current display format (body-only)

Summaries now show one short plain-English sentence about the main body only.
From/To lines and address information are no longer requested or displayed.
Explicit address/header lines are removed from the summary input; original saved
documents and metadata are unchanged. The cache version bypasses old three-line summaries.

## Previous display format (superseded)

Both Upload and Explore show exactly three lines: `From:`, `To:`, and `Crux:`.
The identities refer to the original correspondence, not in-app routing. The AI
returns evidence for those identities and for a short English crux. Unsupported
identities become `Not identified`; malformed or unsupported crux output is rejected.
Long documents use evidence notes followed by one final three-line summary, rather
than displaying a separate summary per part. Model interpretation can still be wrong.
The new cache version prevents reuse of the former long summaries.

Upload summaries and Explore Letters now default to `gemma3:1b` through local Ollama,
restored at the user's request. Source-verification and OCR fixes remain. AI selects complete
source quotations in a structured response; the backend rejects quotations not present
in the supplied text. Category labels and omissions can still be wrong: this is not
a guarantee of semantic accuracy or completeness. Previous summary caches are bypassed
by the new version key. Existing selectable PDF text is reread on a cache miss to recover
headers omitted from older stored bodies; OCR is not rerun automatically.
Draft replies still use their existing model. The Ask Daak Assistant tab remains removed.

Verified on this computer: AMD Ryzen 7 4800H, approximately 16 GB RAM; installed
and successfully ran Gemma 3 1B. Its Ollama download is approximately 815 MB:
https://ollama.com/library/gemma3:1b

Algorithm: read saved text, check a content/model/prompt-version cache, split long
letters into parts, collect evidence notes, produce one three-line summary and cache successful
results. No OCR is repeated by summarisation. Small models can still
misinterpret content: review dates, responsible parties, amounts and required actions.

The model remains loaded for 10 minutes after a request. First use and long letters
take longer. OCR and embeddings still add to total upload-processing time.
Failures are not cached as summaries and do not delete uploaded letters. Retry using
the Explore Letters summary button. Existing extractive caches are preserved but not
used as AI results. No cloud AI service receives letter text.

To use a different installed summary model, set `DAAK_SUMMARY_MODEL` before starting
Streamlit. For another computer, install Ollama and run `ollama pull gemma3:1b` first.
`benchmark_summary.py` compares the models using a synthetic letter, not user data.
