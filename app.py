from pathlib import Path

from extractor import EmailExtractor
from metadata import MetadataExtractor
from metadata_ai import refine_metadata
from database import (
    create_database,
    create_reference_relationships,
    list_email_reference_texts,
    save_email
)
from extractor import SUPPORTED_EXTENSIONS


def _ingest_extracted_documents(emails):
    """Persist already-extracted documents and create their relationships."""
    parser = MetadataExtractor()
    reference_pairs = []
    processed_documents = []
    new_letter_nos = []

    for email in emails:
        print("=" * 60)
        print(f"Processing : {email['filename']}")

        metadata = refine_metadata(parser.extract(email["text"]), email["text"])
        metadata["reference_nos"] = parser.extract_references(email["text"], metadata.get("letter_no"))
        email_id = save_email(metadata, email["filepath"])
        if email_id:
            processed_documents.append({
                "email_id": email_id,
                "filename": email["filename"],
            })
            if metadata.get("letter_no"):
                new_letter_nos.append(metadata["letter_no"])
            for reference_no in metadata.get("reference_nos", []):
                reference_pairs.append((email_id, reference_no))

    # Old letters may refer to a target that is uploaded only now. Scan only
    # stored bodies that mention a newly added letter number; avoid reopening
    # files, rerunning OCR, or regenerating embeddings.
    for stored in list_email_reference_texts(new_letter_nos):
        for reference_no in parser.extract_references(
            stored["body"],
            stored["letter_no"],
        ):
            reference_pairs.append((stored["email_id"], reference_no))

    relationships_created = create_reference_relationships(reference_pairs)
    print(f"Relationships created: {relationships_created}")
    return {
        "emails_found": len(emails),
        "relationships_created": relationships_created,
        "processed_documents": processed_documents,
    }


def ingest_email_files(file_paths):
    """Extract and ingest only the supplied new or changed files."""
    create_database()
    extractor = EmailExtractor()
    emails = []
    seen_paths = set()

    for file_path in file_paths:
        path = Path(file_path).resolve()
        if path in seen_paths or not path.is_file():
            continue
        seen_paths.add(path)
        if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        try:
            emails.append({
                "filename": path.name,
                "filepath": str(path),
                "text": extractor.read_file(str(path)),
            })
        except RuntimeError as error:
            print(f"Skipped {path.name}: {error}")

    print(f"Incremental letters found: {len(emails)}")
    return _ingest_extracted_documents(emails)


def ingest_email_folder(folder_path="emails"):

    print("=" * 60)
    print("LETTER INGESTION STARTED")
    print("=" * 60)

    create_database()

    extractor = EmailExtractor()
    emails = extractor.read_all_emails(folder_path)

    print(f"\nTotal Letters Found : {len(emails)}\n")

    result = _ingest_extracted_documents(emails)

    print("\n")
    print("=" * 60)
    print("LETTER INGESTION COMPLETED")
    print("=" * 60)

    return result


def main():
    ingest_email_folder()


if __name__ == "__main__":
    main()
