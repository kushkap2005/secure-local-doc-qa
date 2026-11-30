"""vision_probe.py - why does a PDF still take minutes to upload after it was uploaded before?

The page-analysis step (page_reader.py) asks a local vision model to describe diagrams, and
keeps the answers in a cache file named after the PDF's SHA-256 hash. This script checks, for
ONE pdf, what state that cache is in and how many vision calls the next upload would make.

It NEVER calls the vision model: it swaps the call for a counter that returns nothing, so it
runs in seconds and cannot change the cache's vision answers.

Run inside Docker (copy the pdf in first):
    docker cp "path/to/file.pdf" secure-doc-qa:/tmp/test.pdf
    docker exec -i secure-doc-qa python - /tmp/test.pdf < eval/vision_probe.py

Or natively, from the project folder with the .venv active:
    python eval/vision_probe.py "path/to/file.pdf"
"""
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd()
for candidate in (HERE.parent / "src", Path.cwd() / "src", Path("/app/src")):
    if candidate.is_dir():
        sys.path.insert(0, str(candidate))

import fitz  # PyMuPDF

import page_reader as pr


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    pdf = sys.argv[-1]

    calls = {"vision": 0}

    def counting_describe(png):          # stands in for the real vision call
        calls["vision"] += 1
        return None
    pr.describe_png = counting_describe

    doc = fitz.open(pdf)
    enricher = pr.PageEnricher(pdf)
    cache_file = Path(enricher.path)
    pages = enricher.cache.get("pages", {})
    stored_vision = sum(1 for entry in pages.values() if entry.get("vision"))

    kinds = {}
    for page in doc:
        kind, _ = enricher.classify(page, page.get_text("text"))
        kinds[kind] = kinds.get(kind, 0) + 1

    start = time.perf_counter()
    for page in doc:
        enricher.enrich(page, page.get_text("text"))
    seconds = time.perf_counter() - start

    print(f"\nPDF: {len(doc)} pages.  Page kinds: {kinds}")
    print(f"Settings: vision on = {getattr(pr, 'ENABLE_VISION', '?')}, ocr on = {getattr(pr, 'ENABLE_OCR', '?')}")
    print(f"Cache folder: {getattr(pr, 'CACHE_DIR', '?')}")
    if cache_file.exists():
        print(f"Cache file for this PDF: EXISTS ({cache_file.stat().st_size} bytes)")
        if not pages:
            print("  ...but it held NO usable pages: wrong passphrase, different settings, or damaged.")
    else:
        print("Cache file for this PDF: MISSING")
    print(f"Pages with a stored vision description: {stored_vision}")
    print(f"Vision calls the next upload would make: {calls['vision']}   (this check took {seconds:.1f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())