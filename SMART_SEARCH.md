# Rule-first extraction and combined search

Newly processed documents use the existing metadata rules first. Missing subject,
letter number, original parties or date, identical sender/receiver, watermark-like
subjects and explicit deadline wording can trigger one local Gemma request. Values
are accepted only with matching source evidence. Reference-only header evidence is
rejected for the current letter number/date. This checks textual support, not semantic
certainty: review important fields. Documents over 24 KB of UTF-8 text skip this fallback
rather than silently dropping content. Network failures preserve the existing rules.
Responses are cached by source text, requested fields, model and extraction version.
Existing documents are not automatically reprocessed or overwritten.

Search letters in Explore and Find Original File now uses:
1. Exact letter number (with a formatting-normalised fallback).
2. SQLite FTS5 prefix-keyword matches across subject, letter number and full body.
3. Local embedding similarity only when there are no exact or keyword matches.

Meaning results are suggestions, not proof of relevance. No chat-model call or repeated
OCR is needed for search. Query vectors are cached in memory; results still query the
current index. The vector index location is project-absolute and existing embeddings
are reused. Uploaded IDs are still embedded incrementally.

On next startup, an additive migration backs up the existing database if needed, adds
the deadline field and metadata cache table, and builds FTS5 from existing records once.
Triggers maintain the text index on subsequent inserts, updates and deletes.

This shared search is restricted to the confirmed single-office installation. It refuses
multi-office use until letter ownership is implemented. Personal mailbox removal does
not remove a letter from this shared search. No live files are deleted by these changes.

Summaries remain in the From / To / Crux format and retain their existing cache.
