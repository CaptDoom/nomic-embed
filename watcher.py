"""Watch the email inbox folder and automatically ingest new documents."""

import time
from pathlib import Path

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from app import ingest_email_files
from embeddings import build_embeddings
from extractor import SUPPORTED_EXTENSIONS
from pdf_ocr import make_pdf_searchable


INBOX_PATH = Path("emails")


class EmailInboxHandler(FileSystemEventHandler):
    def __init__(self):
        self.last_processed = {}

    def on_created(self, event):
        self._handle(event)

    def on_moved(self, event):
        self._handle(event)

    def _handle(self, event):
        if event.is_directory:
            return

        path = Path(getattr(event, "dest_path", None) or event.src_path)
        if path.name.startswith("~$") or path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            return

        # A copied file can trigger an event before writing has finished.
        # Wait until its size stays unchanged for a short period.
        try:
            previous_size = -1
            for _ in range(3):
                time.sleep(1)
                current_size = path.stat().st_size
                if current_size == previous_size:
                    break
                previous_size = current_size
        except FileNotFoundError:
            return

        modified_time = path.stat().st_mtime
        if self.last_processed.get(path) == modified_time:
            return
        self.last_processed[path] = modified_time

        print(f"New document detected: {path.name}")
        try:
            if path.suffix.lower() == ".pdf" and not path.stem.lower().endswith("_searchable"):
                path = make_pdf_searchable(path, remove_original=True)
                print(f"Created searchable PDF: {path.name}")
            result = ingest_email_files([path])
            processed_ids = [
                document["email_id"]
                for document in result.get("processed_documents", [])
            ]
            build_embeddings(processed_ids)
            print(f"Finished processing: {path.name}")
        except RuntimeError as error:
            print(f"Could not process {path.name}: {error}")


def main():
    INBOX_PATH.mkdir(exist_ok=True)
    observer = Observer()
    observer.schedule(EmailInboxHandler(), str(INBOX_PATH), recursive=False)
    observer.start()
    print(f"Watching '{INBOX_PATH}' for DOCX, DOC, PDF, JPG, and JPEG files.")
    print("Press Ctrl+C to stop the watcher.")

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        observer.stop()
    observer.join()


if __name__ == "__main__":
    main()
