"""time_ingest.py - where does the time go when a PDF is uploaded?

Times each stage of ingestion for ONE pdf and prints a small table, so a slow upload can be
blamed on the right step instead of guessed at.

Stages: reading the text, the page analysis step (PageEnricher), the form detection
(form_fields.find_pairs), cutting into chunks, and turning the chunks into embeddings.
It also prints the device the embedding model runs on (cpu, or mps = the Mac's GPU).

Run natively, from the project folder with the .venv active:
    python eval/time_ingest.py "path/to/file.pdf"

Run inside Docker (copy the pdf in first, then run the script through stdin):
    docker compose cp "path/to/file.pdf" app:/tmp/test.pdf
    docker compose exec -T app python - /tmp/test.pdf < eval/time_ingest.py

Read-only: it never touches your database or your documents.
"""
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd()
for candidate in (HERE.parent / "src", Path.cwd() / "src", Path("/app/src")):
    if candidate.is_dir():
        sys.path.insert(0, str(candidate))

import fitz  # PyMuPDF

from form_fields import find_pairs
from ingest import chunk_text

EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"


def timed(label, results, fn):
    start = time.perf_counter()
    value = fn()
    results.append((label, time.perf_counter() - start))
    return value


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    pdf = sys.argv[-1]
    results = []
    doc = fitz.open(pdf)
    pages = len(doc)

    texts = timed("1. read the text of every page", results,
                  lambda: [p.get_text("text") for p in doc])

    def enrich_all():
        try:
            from page_reader import PageEnricher
        except Exception as e:                       # the step is optional for this timing
            return f"skipped ({e})"
        enricher = PageEnricher(pdf)
        for i, page in enumerate(doc):
            enricher.enrich(page, texts[i])
        return "ok"
    enrich_status = timed("2. page analysis (PageEnricher)", results, enrich_all)

    block_counts = [len(p.get_text("blocks")) for p in doc]
    timed("3. form detection (find_pairs)", results, lambda: [find_pairs(p) for p in doc])

    chunks = timed("4. cut the text into chunks", results,
                   lambda: [c for t in texts for c in chunk_text(t)])

    from sentence_transformers import SentenceTransformer
    model = timed("5a. load the embedding model", results, lambda: SentenceTransformer(EMBED_MODEL))
    device = str(getattr(model, "device", "unknown"))
    timed("5b. embed all chunks", results, lambda: model.encode(chunks, show_progress_bar=False))

    try:
        import torch
        threads = torch.get_num_threads()
    except Exception:
        threads = "unknown"

    total = sum(t for _, t in results)
    print(f"\nPDF: {pages} pages, {len(chunks)} chunks, "
          f"most text pieces on one page: {max(block_counts) if block_counts else 0}")
    print(f"Embedding device: {device}   torch threads: {threads}   cpu cores seen: {os.cpu_count()}")
    print(f"Page analysis: {enrich_status}\n")
    for label, seconds in results:
        print(f"  {label:<36} {seconds:7.1f} s   {100 * seconds / total:3.0f}%")
    print(f"  {'total':<36} {total:7.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())