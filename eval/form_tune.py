"""form_tune.py - compare ways of writing a form field, using the REAL values of one PDF.

The reranker's score depends a little on the value text, so wordings that pass on a fake
card can miss on a real one. This script takes your real PDF, finds the fields, and scores
several wordings of each field against the questions people really ask.
Values are never printed, only labels, wordings and scores.

Run from the project folder, with the .venv active:
    python eval/form_tune.py "path/to/Admit Card.pdf"

Read-only: it never touches your database or your documents.
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd()
for candidate in (HERE.parent / "src", Path.cwd() / "src"):
    if candidate.is_dir():
        sys.path.insert(0, str(candidate))

import fitz  # PyMuPDF

from form_fields import SYNONYMS, _key, field_line, find_pairs

EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
RERANK_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
GATE_COS, GATE_RERANK = 0.6, -2.0

# (part of the label to look for, questions people ask, extra words to try in the brackets)
TESTS = [
    ("Name", ["what is the name?", "what is my name?", "what is the candidate name?",
              "who is the candidate?", "what is the applicant's name?"],
     ["what is the name"]),
    ("Test Times and Session", ["what is the shift?", "what is the test timing?",
                                "what time is the exam?", "what is the session?"],
     ["shift", "session", "timing", "exam time", "what is the shift"]),
    ("Date and Day of Test", ["what is the exam date?", "when is the exam?", "what is the date of the test?"],
     ["exam date", "when is the exam", "test date"]),
    ("Reporting", ["what is the reporting time?", "when should I report?", "what is the entry time?"],
     ["reporting time", "when should I report"]),
    ("Gate Closing", ["when does the gate close?", "what is the gate closing time?"],
     ["when does the gate close"]),
]
OTHER = ["what is the capital of France?", "how does photosynthesis work?",
         "what is the refund policy?", "what is the salary of the CEO?"]


def wordings(label, value, extra):
    """The ways of writing one field that we compare."""
    base = field_line(label, value)
    words = SYNONYMS.get(_key(label), []) + extra
    with_extra = f"{label} ({', '.join(words)}): {value}"
    ask = f"What is the {label.lower()}? "
    return {
        "T0 current": base,
        "T1 question first": ask + base,
        "T2 + extra words": with_extra,
        "T3 question + extra": ask + with_extra,
    }


def real_pairs(pdf):
    doc = fitz.open(pdf)
    pairs = []
    for page in doc:
        pairs.extend(find_pairs(page))
    doc.close()
    return pairs


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    pairs = real_pairs(sys.argv[1])
    print(f"\nFields found on the PDF: {len(pairs)}")
    for label, _ in pairs:
        print(f"  - {label}")
    if os.environ.get("FORM_TUNE_NO_MODELS"):
        return 0

    from sentence_transformers import CrossEncoder, SentenceTransformer
    embedder, reranker = SentenceTransformer(EMBED_MODEL), CrossEncoder(RERANK_MODEL)

    for part, questions, extra in TESTS:
        match = [(l, v) for l, v in pairs if part.lower() in l.lower()]
        print(f"\n=== label containing '{part}' ===")
        if not match:
            print("  (no such field on this PDF)")
            continue
        label, value = match[0]
        print(f"  label: {label}")
        print("  score = rerank, * = passes the gate.   questions:")
        for n, q in enumerate(questions, 1):
            print(f"    Q{n}: {q}")
        for name, text in wordings(label, value, extra).items():
            tv = embedder.encode([text], normalize_embeddings=True)[0]
            cells = []
            for q in questions:
                r = float(reranker.predict([(q, text)])[0])
                c = float(tv @ embedder.encode([q], normalize_embeddings=True)[0])
                cells.append(f"{r:6.2f}{'*' if (r >= GATE_RERANK or c >= GATE_COS) else ' '}")
            other = max(float(reranker.predict([(q, text)])[0]) for q in OTHER)
            print(f"  {name:<20}" + " ".join(cells) + f"  | other-topic max {other:6.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())