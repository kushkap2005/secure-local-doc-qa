"""
form_fields.py - recover "Label: value" pairs from form-like PDF pages.

The problem it solves
---------------------
Some PDFs (admit cards, certificates, invoices, application forms) store every
label ("Name", "Application Number") and every value ("...", "...") as separate
pieces of text. On the page they sit side by side, but in the file's text they
can be thousands of characters apart. After the text is cut into chunks, the
labels land in one chunk and the values in another, so a question like "what is
the application number?" finds a label with nothing next to it.

What it does
------------
It looks at WHERE each piece of text sits on the page. A short text at the left
edge, with another piece of text to its right on the same line, is read as
"label: value". If a page has at least MIN_PAIRS of these it is treated as a
form, and the recovered lines are put in front of the page's normal text.

A normal page (paragraphs, slides, two columns) has no such pairs, so it is
returned exactly as it was. Nothing is ever removed, only added.

Used from ingest.py:   text = add_form_fields(page, text)
"""

import re
from typing import List, Tuple

MAX_LABEL_CHARS = 45     # a label is short ...
MAX_LABEL_WORDS = 7      # ... and has only a few words
MAX_VALUE_CHARS = 300    # a value is a field, not a whole paragraph
MIN_PAIRS = 3            # fewer pairs than this: not a form, change nothing
LEFT_FRACTION = 0.25     # labels start in the left quarter of the page
ROW_OVERLAP = 0.5        # two texts are on the same line if they share half their height


def _clean(text: str) -> str:
    """Collapse all whitespace (including line breaks) into single spaces."""
    return re.sub(r"\s+", " ", text).strip()


def _same_row(a, b) -> bool:
    """True if two boxes (x0, y0, x1, y1, ...) overlap vertically by at least half."""
    top = max(a[1], b[1])
    bottom = min(a[3], b[3])
    smaller = min(a[3] - a[1], b[3] - b[1])
    return smaller > 0 and (bottom - top) >= ROW_OVERLAP * smaller


def find_pairs(page) -> List[Tuple[str, str]]:
    """Return the (label, value) pairs found on one page, top to bottom."""
    width = page.rect.width

    # Every piece of typed text on the page with its position.
    # In PyMuPDF a "block" is (x0, y0, x1, y1, text, block_no, block_type);
    # block_type 0 is text, 1 is a picture.
    blocks = []
    for b in page.get_text("blocks"):
        if b[6] != 0:
            continue
        text = _clean(b[4])
        if text:
            blocks.append((b[0], b[1], b[2], b[3], text))
    blocks.sort(key=lambda b: (round(b[1]), b[0]))  # top to bottom, then left to right

    pairs = []
    seen = set()
    for i, label_block in enumerate(blocks):
        x0, y0, x1, y1, text = label_block
        label = text.rstrip(":").strip()

        # Does this look like a label?
        if x0 > LEFT_FRACTION * width:
            continue
        if len(label) > MAX_LABEL_CHARS or len(label.split()) > MAX_LABEL_WORDS:
            continue
        if label.endswith((".", ",", ";")) or not re.search(r"[A-Za-z]", label):
            continue

        # It must be the first text on its line (nothing to its left).
        if any(j != i and m[0] < x0 - 3 and _same_row(label_block, m)
               for j, m in enumerate(blocks)):
            continue

        # Its value is the nearest text to the right on the same line.
        right = [m for j, m in enumerate(blocks)
                 if j != i and m[0] >= x1 - 3 and _same_row(label_block, m)]
        if not right:
            continue
        value = min(right, key=lambda m: m[0])[4]
        if len(value) > MAX_VALUE_CHARS or not re.search(r"[A-Za-z0-9]", value):
            continue

        pair = (label, value)
        if pair not in seen:
            seen.add(pair)
            pairs.append(pair)

    return pairs


def add_form_fields(page, text: str) -> str:
    """Put the recovered 'Label: value' lines in front of the page text.

    Returns `text` unchanged unless the page looks like a form. It also never
    lets a problem in this helper stop an upload: on any error it returns the
    original text.
    """
    try:
        pairs = find_pairs(page)
    except Exception:
        return text
    if len(pairs) < MIN_PAIRS:
        return text
    lines = "\n".join(f"{label}: {value}" for label, value in pairs)
    return f"Form fields on this page (label: value):\n{lines}\n\n{text}"