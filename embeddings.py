"""Create local Ollama embeddings for SQLite email bodies and store them in ChromaDB."""

import os
from pathlib import Path

import requests

from database import get_session, log_processing_stage
from models import Email, EmailBody


OLLAMA_URL = "http://localhost:11434/api/embed"
EMBEDDING_MODEL = "nomic-embed-text"
CHROMA_PATH = str(Path(__file__).resolve().parent / "chromadb")
COLLECTION_NAME = "email_bodies"


def embed_texts(texts):
    """Ask the locally running Ollama server to embed a batch of text."""
    try:
        response = requests.post(
            OLLAMA_URL,
            json={"model": EMBEDDING_MODEL, "input": texts},
            timeout=120,
        )
        response.raise_for_status()
    except requests.RequestException as error:
        raise RuntimeError(
            "Could not contact Ollama. Start Ollama and make sure "
            f"'{EMBEDDING_MODEL}' is installed."
        ) from error

    embeddings = response.json().get("embeddings")
    if not embeddings or len(embeddings) != len(texts):
        raise RuntimeError("Ollama returned an invalid embedding response.")
    return embeddings


def get_email_records(email_ids=None):
    """Return all letter bodies, or only the requested database IDs."""
    session = get_session()
    try:
        query = session.query(Email, EmailBody).join(
            EmailBody,
            Email.email_id == EmailBody.email_id,
        )
        if email_ids is not None:
            unique_ids = sorted({int(email_id) for email_id in email_ids})
            if not unique_ids:
                return []
            query = query.filter(Email.email_id.in_(unique_ids))
        return query.all()
    finally:
        session.close()


def build_embeddings(email_ids=None):
    """Upsert all letter bodies, or only the supplied incremental IDs."""
    try:
        import chromadb
    except ImportError as error:
        raise RuntimeError("ChromaDB is not installed. Run: python -m pip install -r requirements.txt") from error

    records = get_email_records(email_ids)
    if not records:
        print("No letter bodies require embedding.")
        return 0

    documents = []
    ids = []
    metadatas = []
    for email, body in records:
        documents.append(f"Subject: {email.subject or ''}\n\n{body.body}")
        ids.append(str(email.email_id))
        metadatas.append({
            "email_id": email.email_id,
            "letter_no": email.letter_no or "",
            "date": email.date or "",
        })

    embeddings = embed_texts(documents)
    os.makedirs(CHROMA_PATH, exist_ok=True)
    client = chromadb.PersistentClient(path=CHROMA_PATH)
    collection = client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )
    collection.upsert(ids=ids, documents=documents, embeddings=embeddings, metadatas=metadatas)
    log_processing_stage([email.email_id for email, _ in records], "Embedding Generation", "Success")
    print(f"Indexed {len(records)} letter body/bodies in ChromaDB.")
    return len(records)


if __name__ == "__main__":
    build_embeddings()
