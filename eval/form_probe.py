"""form_probe.py - show what the app would store for ONE real form PDF, and how questions score.

Use it when a question about a form fails and you want to see why.

Run from the project folder, with the .venv active:
    python eval/form_probe.py "path/to/Admit Card.pdf" "what is the shift?" "what is the name?"

What it prints
--------------
1. Every chunk the app would store for the PDF. Values are HIDDEN (each letter or digit
   becomes *), so the output is safe to paste into a chat. Labels stay visible.
2. For each question: the gate decision and the three best chunks with their scores.

Read-only: it never touches your database or your documents.
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd()
for candidate in (HERE.parent / "src", Path.cwd() / "src"):
    if candidate.is_dir():
        sys.path.insert(0, str(candidate))

from ingest import ingest_pdf

EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
RERANK_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
DEFAULT_QUESTIONS = ["what is the shift?"]


def hide(value: str) -> str:
    """Every letter or digit becomes *, so no personal data is shown."""
    return re.sub(r"[A-Za-z0-9]", "*", value)[:40]


def short_id(chunk) -> str:
    """c0 / f3 ... : the last part of the chunk id."""
    return chunk.chunk_id.rsplit("_", 1)[-1].rjust(4)


def safe_view(chunk) -> str:
    """A printable version of a chunk with its values hidden."""
    text = " ".join(chunk.text.split())
    suffix = chunk.chunk_id.rsplit("_", 1)[-1]
    if not (suffix.startswith("f") and suffix[1:].isdigit()):
        return f"(page text, {len(text)} characters; first words: {hide(text[:30])})"
    if text.startswith("What are the details?"):
        return f"(overview line, {len(text)} characters)"
    for divider in ("): ", ": "):
        if divider in text:
            label, value = text.split(divider, 1)
            return f"{label}{divider}{hide(value)}"
    return hide(text)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    pdf = sys.argv[1]
    questions = sys.argv[2:] or DEFAULT_QUESTIONS
    chunks = ingest_pdf(pdf)
    print(f"\nChunks the app would store: {len(chunks)}  (values hidden)")
    for c in chunks:
        print(f"  {short_id(c)}  p{c.page_number}  {safe_view(c)}")

    from sentence_transformers import CrossEncoder, SentenceTransformer
    try:
        from rag_pipeline import COSINE_GATE, RERANK_GATE
    except Exception:
        COSINE_GATE, RERANK_GATE = 0.6, -2.0
    embedder, reranker = SentenceTransformer(EMBED_MODEL), CrossEncoder(RERANK_MODEL)
    texts = [c.text for c in chunks]
    vecs = embedder.encode(texts, normalize_embeddings=True)

    print(f"\nGate: answer if cosine >= {COSINE_GATE} OR rerank >= {RERANK_GATE}")
    for q in questions:
        qv = embedder.encode([q], normalize_embeddings=True)[0]
        cos = [float(v @ qv) for v in vecs]
        rr = [float(s) for s in reranker.predict([(q, t) for t in texts])]
        order = sorted(range(len(texts)), key=lambda i: rr[i], reverse=True)
        answers = max(cos) >= COSINE_GATE or rr[order[0]] >= RERANK_GATE
        print(f"\nQ: {q}\n  -> {'ANSWER' if answers else 'REFUSE'}   "
              f"best cosine {max(cos):.2f}, best rerank {rr[order[0]]:.2f}")
        for i in order[:3]:
            print(f"     cos {cos[i]:.2f}  rerank {rr[i]:6.2f}  {short_id(chunks[i])}  {safe_view(chunks[i])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())