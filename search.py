"""Search email bodies semantically using local Ollama embeddings and ChromaDB."""

import sys
import re
from functools import lru_cache
from sqlalchemy import text
from database import get_session, letter_number_key
from models import Email, User

from embeddings import CHROMA_PATH, COLLECTION_NAME, embed_texts


@lru_cache(maxsize=128)
def _query_embedding(query):
    return embed_texts([query])[0]


def retrieve(query, limit=3):
    """Return the most semantically relevant stored email bodies."""
    try:
        import chromadb
    except ImportError as error:
        raise RuntimeError("ChromaDB is not installed. Run: python -m pip install -r requirements.txt") from error

    client = chromadb.PersistentClient(path=CHROMA_PATH)
    collection = client.get_collection(COLLECTION_NAME)
    count = collection.count()
    if not count:
        return []
    result = collection.query(query_embeddings=[_query_embedding(query)], n_results=min(limit, count))

    return [
        {"metadata": metadata, "document": document, "distance": distance}
        for metadata, document, distance in zip(
        result["metadatas"][0], result["documents"][0], result["distances"][0]
        )
    ]


def search_letters(query, user_id, allow_semantic=True, limit=50):
    """Exact number first, indexed keyword search next, semantic suggestions last."""
    query = query.strip()
    if not query:
        return [], "Enter a subject, letter number or description."
    with get_session() as db:
        user = db.get(User, user_id)
        if not user or not user.is_active:
            raise PermissionError("Sign in with an active account.")
        if len(db.query(User.office_key).distinct().all()) != 1:
            raise PermissionError("Configure document office ownership before using multi-office search.")
        def rows(ids, method):
            found = {e.email_id: e for e in db.query(Email).filter(Email.email_id.in_(ids))}
            return [dict(email_id=e.email_id, letter_no=e.letter_no or "Unknown", subject=e.subject or "No subject",
                         date=e.date or "Unknown", source_filename=e.source_filename or "", match_type=method)
                    for i in ids if (e := found.get(i))]
        # Compare number candidates, never treat similar numbers as exact matches.
        direct = db.query(Email.email_id).filter(Email.letter_no == query).all()
        ids = [r[0] for r in direct]
        if not ids and any(c.isdigit() for c in query):
            number = letter_number_key(query)
            ids = [i for i, value in db.query(Email.email_id, Email.letter_no) if value and letter_number_key(value) == number]
        if ids:
            return rows(ids[:limit], "Exact number"), "Exact letter-number match."
        words = re.findall(r"\w+", query, re.UNICODE)
        if not words:
            return [], "Enter words or a letter number."
        expression = " AND ".join('"' + word.replace('"', '""') + '"*' for word in words)
        ids = [r[0] for r in db.execute(text(
            "SELECT rowid FROM letter_fts WHERE letter_fts MATCH :query ORDER BY bm25(letter_fts,5,8,1) LIMIT :limit"
        ), {"query": expression, "limit": limit})]
        if ids:
            return rows(ids, "Keyword"), "Keyword matches in subject, letter number or full letter text."
        if not allow_semantic:
            return [], "No keyword matches."
        try:
            matches = retrieve(query, limit=min(10, limit))
            ids = list(dict.fromkeys(int(m["metadata"]["email_id"]) for m in matches))
        except Exception:
            return [], "No keyword matches. Meaning search is unavailable; check Ollama and the document search index."
        return rows(ids, "Meaning suggestion"), "Meaning-based suggestions—not exact matches. Check the original letter."


def search(query, limit=3):
    for item in retrieve(query, limit):
        metadata = item["metadata"]
        document = item["document"]
        distance = item["distance"]
        print("=" * 60)
        print(f"Letter: {metadata['letter_no'] or 'Unknown'}")
        print(f"Date: {metadata['date'] or 'Unknown'}")
        print(f"Similarity distance: {distance:.4f}")
        print(document)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit('Usage: python search.py "your question"')
    search(" ".join(sys.argv[1:]))
