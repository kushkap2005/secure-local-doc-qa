"""form_check.py - does a form PDF now get answered, and are wrong questions still refused?

What it does
------------
1. Draws a small fake admit card (made-up data, no real person) with the labels
   and values stored separately, like a real one.
2. Runs it through the app's real ingest code (ingest_pdf), so it tests exactly
   the text the app will store.
3. Scores each question against every stored chunk with the app's own two models
   (cosine with the embedder, the cross-encoder reranker) and applies the real
   gate: answer if cosine >= COSINE_GATE OR rerank >= RERANK_GATE.
4. Expects: questions about the form -> ANSWER, with the right field on top;
   questions about something else -> REFUSE.

Read-only: it never touches your database, your documents or the language model.

Run from the project folder, with the Docker app running:
    docker compose exec -T app python - < eval/form_check.py
or without Docker, with the .venv active:
    python eval/form_check.py
"""
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd()
for candidate in (HERE.parent / "src", Path.cwd() / "src", Path("/app/src")):
    if candidate.is_dir():
        sys.path.insert(0, str(candidate))

import fitz  # PyMuPDF

from ingest import ingest_pdf

EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
RERANK_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"

# (label, value) - all made up
FORM = [
    ("Name", "Alice Example"),
    ("Application Number", "20260451237"),
    ("Roll Number", "RN-884213"),
    ("Date of Birth", "14-03-2004"),
    ("Gender", "Female"),
    ("Father's Name", "Robert Example"),
    ("Exam Date", "12-12-2026"),
    ("Exam Centre", "Springfield Public School"),
    ("Reporting Time", "08:30 AM"),
    ("Category", "General"),
]

RULES = ("Candidates must carry a printed copy of this admit card and a valid photo "
         "identity card to the examination hall. Mobile phones, smart watches and "
         "calculators are not allowed inside the hall. Candidates must reach the centre "
         "before the reporting time and must follow every instruction given by the invigilator. ") * 2

# question, text that must be in the top-ranked chunk
SHOULD_ANSWER = [
    ("what is the name?", "Alice Example"),
    ("what is the candidate name?", "Alice Example"),
    ("what is the applicant's name?", "Alice Example"),
    ("tell me the candidate's name", "Alice Example"),
    ("who is the candidate?", "Alice Example"),
    ("what is the application number?", "20260451237"),
    ("what is the roll number?", "RN-884213"),
    ("what is the date of birth?", "14-03-2004"),
    ("when was the candidate born?", "14-03-2004"),
    ("what is the DOB?", "14-03-2004"),
    ("what is the candidate's birthday?", "14-03-2004"),
    ("what is the gender?", "Female"),
    ("what is the father's name?", "Robert Example"),
    ("what is the exam date?", "12-12-2026"),
    ("where is the exam centre?", "Springfield Public School"),
    ("what is the reporting time?", "08:30 AM"),
]
SHOULD_REFUSE = [
    "what is the capital of France?",
    "how does photosynthesis work?",
    "what is the refund policy?",
    "what is the salary of the CEO?",
    "who won the football world cup in 2018?",
    "how do I reset my router password?",
]


def build_chunks():
    folder = tempfile.mkdtemp()
    path = os.path.join(folder, "Fake Admit Card.pdf")
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    # labels first, values second - the same order a real admit card stores them
    for i, (label, _) in enumerate(FORM):
        page.insert_text((40, 120 + i * 30), label, fontsize=11)
    for i, (_, value) in enumerate(FORM):
        page.insert_text((190, 120 + i * 30), value, fontsize=11)
    page.insert_textbox(fitz.Rect(40, 470, 555, 780), RULES, fontsize=10)
    doc.save(path)
    doc.close()
    return ingest_pdf(path)


def main():
    chunks = build_chunks()
    ids = [c.chunk_id for c in chunks]
    print(f"\nChunks made: {len(chunks)}  (ids unique: {len(ids) == len(set(ids))})")
    for c in chunks:
        print(f"  {c.chunk_id:<32} {' '.join(c.text.split())[:80]}")
    if os.environ.get("FORM_CHECK_NO_MODELS"):
        return 0

    from sentence_transformers import CrossEncoder, SentenceTransformer
    try:
        from rag_pipeline import COSINE_GATE, RERANK_GATE
    except Exception:
        COSINE_GATE, RERANK_GATE = 0.6, -2.0

    embedder = SentenceTransformer(EMBED_MODEL)
    reranker = CrossEncoder(RERANK_MODEL)
    texts = [c.text for c in chunks]
    chunk_vecs = embedder.encode(texts, normalize_embeddings=True)

    def judge(question):
        qv = embedder.encode([question], normalize_embeddings=True)[0]
        cos = [float(v @ qv) for v in chunk_vecs]
        rr = [float(s) for s in reranker.predict([(question, t) for t in texts])]
        best = max(range(len(texts)), key=lambda i: rr[i])
        answers = max(cos) >= COSINE_GATE or rr[best] >= RERANK_GATE
        return answers, max(cos), rr[best], texts[best]

    print(f"\nGate: answer if cosine >= {COSINE_GATE} OR rerank >= {RERANK_GATE}")
    problems = 0

    print("\nQuestions about the form (expect ANSWER, right field on top):")
    for q, expected in SHOULD_ANSWER:
        answers, cos, rr, top = judge(q)
        right = expected in top
        ok = answers and right
        problems += not ok
        note = "" if ok else ("   <-- REFUSED" if not answers else "   <-- WRONG FIELD ON TOP")
        print(f"  {'ok  ' if ok else 'FAIL'} {q:<36} cos {cos:.2f}  rerank {rr:6.2f}  "
              f"-> {'ANSWER' if answers else 'REFUSE'}{note}")

    print("\nQuestions about something else (expect REFUSE):")
    for q in SHOULD_REFUSE:
        answers, cos, rr, _ = judge(q)
        ok = not answers
        problems += not ok
        print(f"  {'ok  ' if ok else 'FAIL'} {q:<36} cos {cos:.2f}  rerank {rr:6.2f}  "
              f"-> {'ANSWER' if answers else 'REFUSE'}{'' if ok else '   <-- SHOULD REFUSE'}")

    print("\nCHECK PASSED" if problems == 0 else f"\nCHECK FAILED ({problems} problem(s))")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())