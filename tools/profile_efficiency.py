"""Profile hot paths with dummy data. Run before and after Phase 2 changes."""
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageDraw
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ask
import dak_router
import database
from extractor import EmailExtractor
from metadata import MetadataExtractor
from models import Base, DakTriage, Email, EmailBody, Relationship, User


def make_scan_pdf(path):
    image = Image.new("RGB", (1240, 1754), "white")
    draw = ImageDraw.Draw(image)
    lines = [
        "HQ 99 SAMPLE BRIGADE",
        "2002/2/G",
        "12 Dec 2026",
        "Subject: Training exercise",
        "1. Units will nominate teams for the exercise by 20 Jan 2027.",
        "2. Nomination letters must reach this HQ before 10 Jan 2027.",
    ]
    for index, line in enumerate(lines):
        draw.text((80, 80 + index * 40), line, fill="black")
    image.save(path, "PDF", resolution=150)


def setup_db(email_count=400):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    database.SessionLocal = factory
    with factory() as db:
        db.add(User(user_id=1, username="clerk", username_key="clerk",
                    password_hash="x", appointment="Clerk", section="Central Registry"))
        db.add(User(user_id=2, username="q1", username_key="q1",
                    password_hash="x", appointment="DAQMG", section="Q Branch"))
        for number in range(1, email_count + 1):
            db.add(Email(
                email_id=number,
                letter_no=f"7000/{number}/G",
                subject=f"Training exercise number {number}",
                sender="HQ 99 Sample Bde",
                receiver="All Units",
                date="12 Dec 2026",
                document_hash=f"{number:064d}",
            ))
            db.add(EmailBody(
                email_id=number,
                body="1. Units will nominate teams for the exercise by 20 Jan 2027. "
                     * 10,
            ))
        db.add(Relationship(source_email_id=1, target_email_id=2, relation="REFERS_TO"))
        db.commit()
    return engine, factory


def main():
    results = {}
    with tempfile.TemporaryDirectory() as folder:
        scan_path = Path(folder) / "dummy_scan.pdf"
        make_scan_pdf(scan_path)

        engine, factory = setup_db(400)
        with factory() as db:
            email = Email(
                email_id=1000, letter_no="2002/2/G", subject="Training exercise",
                sender="HQ 99 Sample Bde", receiver="All Units", date="12 Dec 2026",
                document_hash="e" * 64, source_filename="dummy_scan.pdf",
                source_filepath=str(scan_path),
            )
            db.add(email)
            db.add(EmailBody(
                email_id=1000,
                body="HQ 99 SAMPLE BRIGADE\n2002/2/G\n12 Dec 2026\n"
                     "Subject: Training exercise\n"
                     "1. Units will nominate teams for the exercise by 20 Jan 2027.\n"
                     "2. Nomination letters must reach this HQ before 10 Jan 2027.",
            ))
            db.commit()

        # 1. Source re-read cost for draft/summary (before: read_file called; after: stored body)
        start = time.perf_counter()
        text = EmailExtractor().read_file(str(scan_path))
        results["source_reread_seconds"] = round(time.perf_counter() - start, 3)
        results["source_reread_chars"] = len(text)

        # 2. get_email_details with 400 emails
        queries = 0

        def count_queries(*args, **kwargs):
            nonlocal queries
            queries += 1

        event.listen(engine, "before_cursor_execute", count_queries)
        start = time.perf_counter()
        for _ in range(30):
            database.get_email_details(1)
        elapsed = time.perf_counter() - start
        event.remove(engine, "before_cursor_execute", count_queries)
        results["get_email_details_ms_per_call"] = round(elapsed / 30 * 1000, 2)
        results["get_email_details_queries_per_call"] = round(queries / 30, 1)

        # 3. Upload reference refresh when one new letter is added
        parser = MetadataExtractor()
        new_letter_nos = ["7000/401/G"]
        start = time.perf_counter()
        try:
            stored = database.list_email_reference_texts(new_letter_nos)
            filter_mode = "new-letter"
        except TypeError:
            stored = database.list_email_reference_texts()
            filter_mode = "full-scan"
        scanned = 0
        for item in stored:
            scanned += len(item["body"])
            parser.extract_references(item["body"], item["letter_no"])
        results["reference_refresh_mode"] = filter_mode
        results["reference_refresh_bodies"] = len(stored)
        results["reference_refresh_seconds"] = round(time.perf_counter() - start, 4)
        results["reference_refresh_chars"] = scanned

        # 4. Triage first render: classification only vs classification + real draft
        start = time.perf_counter()
        dak_router.triage_email(1000, 1, draft=False)
        results["triage_classify_seconds"] = round(time.perf_counter() - start, 3)
        try:
            start = time.perf_counter()
            dak_router.triage_email(1000, 1, redraft=True)
            results["triage_classify_plus_draft_seconds"] = round(time.perf_counter() - start, 3)
        except Exception as error:
            results["triage_classify_plus_draft_seconds"] = "error: " + str(error)[:80]

        # 5. Draft total including real Ollama call (before: OCR + model; after: model only)
        try:
            with factory() as db:
                db.query(DakTriage).delete()
                db.commit()
            start = time.perf_counter()
            ask.generate_reply_report(1000)
            results["draft_total_seconds"] = round(time.perf_counter() - start, 3)
        except Exception as error:
            results["draft_total_seconds"] = "error: " + str(error)[:80]

        engine.dispose()

    for key, value in results.items():
        print(f"{key}: {value}")


if __name__ == "__main__":
    main()
