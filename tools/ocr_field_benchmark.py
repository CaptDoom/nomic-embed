"""Measure OCR + parser field accuracy on synthetic dummy scans.

No real letter content is used. Generates dummy PDFs with skew, stamps,
watermarks, low resolution and numbered reference lists, runs the normal
searchable-PDF OCR path and compares sender, letter number, date and subject.

Usage: .venv/Scripts/python.exe tools/ocr_field_benchmark.py [--variants ...]
"""
import argparse
import os
import re
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from metadata import MetadataExtractor  # noqa: E402
from pdf_ocr import direct_pdf_pages, make_pdf_searchable  # noqa: E402

FIELDS = ("sender", "letter_no", "date", "subject")

DETAILS = {
    "Q": {
        "sender_lines": ["HQ 99 Sample Bde", "PIN - 900000", "c/o 56 APO"],
        "letter_no": "7012/101/Q2",
        "date": "12 Dec 2026",
        "subject": "ATT OF VEHS FOR THE PD FROM 01 JAN 2026",
        "body": [
            "1. Ref your letter No 1001/1/A dt 12 Dec 2026.",
            "2. This HQ letter No 7012/Q2 dt 23 Dec 2025.",
            "3. Vehs will be moved by 20 Jan 2027.",
        ],
    },
    "G": {
        "sender_lines": ["HQ 99 Sample Bde", "PIN - 900000", "c/o 56 APO"],
        "letter_no": "2002/2/G",
        "date": "14 Dec 2026",
        "subject": "ANNUAL TRAINING EXERCISE AND FIRING PRACTICE",
        "body": [
            "1. Ref your letter No 1500/7/A dt 10 Dec 2026.",
            "2. Units will nominate teams for the exercise by 20 Jan 2027.",
        ],
    },
    "A": {
        "sender_lines": ["HQ 99 Sample Bde", "PIN - 900000", "c/o 56 APO"],
        "letter_no": "1003/1/A",
        "date": "16 Dec 2026",
        "subject": "ANNUAL LEAVE PLAN AND POSTING DOCUMENTATION",
        "body": [
            "1. Ref your letter No 0777/2/G dt 09 Dec 2026.",
            "2. Units will forward the leave plan by 15 Jan 2027.",
        ],
    },
}

VARIANTS = ("clean", "skew", "stamp", "watermark", "refs_top", "combo", "lowres_skew")
BASE_DPI = 200


def _font(size):
    for name in ("arial.ttf", "DejaVuSans.ttf"):
        for folder in (Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts", Path("/usr/share/fonts")):
            path = folder / name
            if path.is_file():
                return ImageFont.truetype(str(path), size)
    return ImageFont.load_default()


def _draw_line(draw, xy, text, font, fill=(20, 20, 20)):
    draw.text(xy, text, font=font, fill=fill)


def render_letter(key, variant, scan_dpi):
    info = DETAILS[key]
    scale = scan_dpi / BASE_DPI
    width, height = int(1654 * scale), int(2339 * scale)
    image = Image.new("RGB", (width, height), (250, 248, 242))
    draw = ImageDraw.Draw(image)
    body_font = _font(int(27 * scale))
    title_font = _font(int(30 * scale))
    x = int(150 * scale)
    y = int(150 * scale)
    step = int(48 * scale)

    for line in info["sender_lines"]:
        _draw_line(draw, (x, y), line, body_font)
        y += step
    y += int(10 * scale)
    if variant in ("refs_top", "combo"):
        for line in info["body"]:
            _draw_line(draw, (x, y), line, body_font)
            y += step
        y += int(10 * scale)
    header = f'{info["letter_no"]}      {info["date"]}'
    _draw_line(draw, (x, y), header, title_font)
    y += step
    _draw_line(draw, (x, y), "All Units", body_font)
    y += step + int(10 * scale)
    _draw_line(draw, (x, y), info["subject"], title_font)
    y += step + int(20 * scale)
    for line in info["body"]:
        _draw_line(draw, (x, y), line, body_font)
        y += step

    if variant in ("watermark", "combo"):
        overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
        mark_font = _font(int(80 * scale))
        mark = Image.new("RGBA", image.size, (0, 0, 0, 0))
        md = ImageDraw.Draw(mark)
        md.text((int(120 * scale), int(height * 0.45)), "CONFIDENTIAL  WATERMARK COPY", font=mark_font, fill=(120, 120, 120, 70))
        mark = mark.rotate(32, resample=Image.BICUBIC, center=(width // 2, height // 2))
        overlay.alpha_composite(mark)
        image = Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")
        draw = ImageDraw.Draw(image)

    if variant in ("stamp", "combo"):
        stamp = Image.new("RGBA", image.size, (0, 0, 0, 0))
        sd = ImageDraw.Draw(stamp)
        box = (int(width * 0.55), int(height * 0.60), int(width * 0.95), int(height * 0.74))
        sd.rectangle(box, outline=(170, 30, 30, 170), width=max(2, int(4 * scale)))
        sd.text((box[0] + int(20 * scale), box[1] + int(18 * scale)), "RECEIVED", font=_font(int(36 * scale)), fill=(170, 30, 30, 180))
        sd.text((box[0] + int(20 * scale), box[1] + int(75 * scale)), "24 DEC 2026", font=_font(int(28 * scale)), fill=(170, 30, 30, 180))
        stamp = stamp.rotate(-12, resample=Image.BICUBIC, center=(width // 2, height // 2))
        image = Image.alpha_composite(image.convert("RGBA"), stamp).convert("RGB")

    if variant in ("skew", "combo", "lowres_skew"):
        image = image.rotate(2.5, resample=Image.BICUBIC, expand=False, fillcolor=(250, 248, 242))
    # Mild blur for scan-like edges.
    image = image.filter(ImageFilter.GaussianBlur(0.4))
    return image


def norm(value):
    return re.sub(r"[^a-z0-9]+", " ", (value or "").casefold()).strip()


def sender_ok(extracted, info):
    text = norm(extracted)
    if not text or "ref" in text or re.search(r"\b1\s+ref\b", text):
        return False
    return all(norm(part) in text for part in info["sender_lines"])


def subject_ok(extracted, info):
    truth = norm(info["subject"]).split()
    got = set(norm(extracted).split())
    return bool(truth) and sum(1 for word in truth if word in got) / len(truth) >= 0.8


def run(variants, keys, workdir):
    parser = MetadataExtractor()
    results = {}
    failures = []
    for variant in variants:
        for key in keys:
            dpi = 120 if variant == "lowres_skew" else BASE_DPI
            image = render_letter(key, variant, dpi)
            pdf = Path(workdir) / f"{variant}_{key}.pdf"
            image.save(pdf, "PDF", resolution=dpi)
            started = time.perf_counter()
            make_pdf_searchable(pdf)
            text = "\n".join(direct_pdf_pages(pdf.with_name(pdf.stem + "_searchable.pdf")))
            elapsed = time.perf_counter() - started
            meta = parser.extract(text)
            info = DETAILS[key]
            checks = {
                "sender": sender_ok(meta["sender"], info),
                "letter_no": norm(meta["letter_no"]) == norm(info["letter_no"]),
                "date": norm(meta["date"]) == norm(info["date"]),
                "subject": subject_ok(meta["subject"], info),
            }
            results[(variant, key)] = (checks, elapsed, meta)
            for field, passed in checks.items():
                if not passed:
                    failures.append((variant, key, field, meta))
    return results, failures


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variants", nargs="+", default=list(VARIANTS))
    ap.add_argument("--keys", nargs="+", default=list(DETAILS))
    args = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        results, failures = run(args.variants, args.keys, tmp)

    counts = {field: 0 for field in FIELDS}
    total = len(results)
    times = []
    for variant in args.variants:
        row = []
        for key in args.keys:
            checks, elapsed, _ = results[(variant, key)]
            times.append(elapsed)
            for field in FIELDS:
                counts[field] += int(checks[field])
            row.append("".join("Y" if checks[f] else "." for f in FIELDS))
        print(f"{variant:12s} {' '.join(row)}")
    print(f"Summary ({total} scans): " + ", ".join(
        f"{field} {counts[field]}/{total} ({100 * counts[field] / total:.0f}%)" for field in FIELDS))
    print(f"OCR time: total {sum(times):.1f}s, average {sum(times) / len(times):.2f}s/scan")
    if failures:
        print("\nFailures:")
        for variant, key, field, meta in failures[:40]:
            value = meta.get(field)
            print(f"- {variant}/{key}/{field}: {value!r}")
        if len(failures) > 40:
            print(f"... and {len(failures) - 40} more")


if __name__ == "__main__":
    main()
