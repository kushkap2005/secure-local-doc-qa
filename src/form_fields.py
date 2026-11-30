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
form.

Each pair then becomes its OWN small chunk, written as "What is the name? Name
(candidate name, applicant name, ...): Alice". Two reasons, both measured with the app's reranker:
  1. A short chunk scores far higher than one big chunk holding twelve fields.
  2. The reranker matches words, not meaning. A question says "candidate" but the
     form says "Name", so a few synonyms (the SYNONYMS table below) are written
     next to the label when the chunk is created. This only changes the stored
     text, never the answer rules, and a question about something else still
     scores far below the refusal gate.

One more line holds ALL the fields together (overview_line), so broad questions
such as "what are the details?" or "summarize the admit card" can be answered.

A normal page (paragraphs, slides, two columns) has no such pairs, so nothing
extra is created for it.

Used from ingest.py:   form_lines[page_number] = page_field_lines(page, file_name)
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


# Words people use in questions, written next to the form's own label.
# Keys are labels in lower case with punctuation removed (see _key). Edit freely.
# Wordings chosen by measuring them with the app's reranker (eval/form_check.py): the label's
# own words plus the phrases people really ask with. Keep them short and about that one field.
NAME_WORDS = ["candidate name", "applicant name", "who is the candidate", "what is the name"]
BIRTH_WORDS = ["born", "birthday", "when was the candidate born"]

SYNONYMS = {
    "name": NAME_WORDS,
    "candidate name": NAME_WORDS,
    "candidates name": NAME_WORDS,
    "name of candidate": NAME_WORDS,
    "name of the candidate": NAME_WORDS,
    "applicant name": NAME_WORDS,
    "applicants name": NAME_WORDS,
    "full name": NAME_WORDS,
    "fathers name": ["father", "parent"],
    "father name": ["father", "parent"],
    "name of father": ["father", "parent"],
    "mothers name": ["mother", "parent"],
    "mother name": ["mother", "parent"],
    "name of mother": ["mother", "parent"],
    "application number": ["registration number", "application ID"],
    "application no": ["registration number", "application ID", "application number"],
    "application id": ["registration number", "application number"],
    "registration number": ["application number", "registration ID"],
    "registration no": ["application number", "registration number"],
    "roll number": ["roll no", "seat number", "hall ticket number"],
    "roll no": ["roll number", "seat number", "hall ticket number"],
    "date of birth": ["DOB"] + BIRTH_WORDS,
    "dob": ["date of birth"] + BIRTH_WORDS,
    "birth date": ["date of birth", "DOB"] + BIRTH_WORDS,
    "gender": ["sex", "male or female"],
    "sex": ["gender", "male or female"],
    "exam date": ["date of exam", "examination date", "test date"],
    "date of exam": ["exam date", "examination date", "test date"],
    "date of examination": ["exam date", "test date"],
    "exam centre": ["exam center", "venue", "test centre"],
    "exam center": ["exam centre", "venue", "test center"],
    "test centre": ["exam centre", "venue", "test center"],
    "test center": ["exam center", "venue", "test centre"],
    "test city": ["exam city", "city", "venue"],
    "exam city": ["test city", "city", "venue"],
    "reporting time": ["report at", "entry time", "time"],
    "email": ["email address", "email ID", "mail"],
    "email id": ["email address", "email", "mail"],
    "mobile number": ["phone number", "contact number", "mobile no"],
    "mobile no": ["phone number", "contact number", "mobile number"],
    "phone number": ["mobile number", "contact number"],
    "contact number": ["phone number", "mobile number"],
    "address": ["residence", "location"],
    "nationality": ["country", "citizen"],
    # labels seen on a real admit card
    "emergency contact": ["emergency number", "emergency phone", "who to contact in an emergency"],
    "pwd": ["person with disability", "disability category"],
    "date and day of test": ["exam date", "when is the exam", "test date"],
    "test times and session": ["shift", "session", "timing", "exam time", "what is the shift"],
    "reporting entry time at centre": ["reporting time", "when should I report"],
    "gate closing time of centre": ["gate closing time", "when does the gate close"],
}


def _key(label: str) -> str:
    """'Candidate's Name:' -> 'candidates name' (lower case, no punctuation)."""
    label = re.sub(r"['\u2019`]", "", label.lower())
    return re.sub(r"[^a-z0-9]+", " ", label).strip()


def field_line(label: str, value: str) -> str:
    """One field as one line: the question form of the label first, then the field.

    Name, 'Alice'  ->  What is the name? Name (candidate name, ..., what is the name): Alice
    Hall, 'B-12'   ->  What is the hall? Hall: B-12            (label not in the table)

    The question comes first because the reranker scores a passage far higher when it
    opens with the words of the question. The brackets add the words people use for
    labels the table knows. Both were measured with the app's reranker.
    """
    label = label.rstrip(": ")
    ask = f"What is the {label.lower()}? "
    extra = SYNONYMS.get(_key(label))
    if extra:
        return f"{ask}{label} ({', '.join(extra)}): {value}"
    return f"{ask}{label}: {value}"


OVERVIEW_WORDS = ["summary", "all fields", "test day details", "candidate details"]
MAX_OVERVIEW_CHARS = 1500   # keep the overview a small chunk even for a long form


def overview_line(title: str, pairs: List[Tuple[str, str]]) -> str:
    """One line holding every field of the page, for broad questions.

    'what are the details?' or 'summarize the card' name no single field, so the
    one-field chunks cannot match them. This line can. The title is the file name,
    so 'summarize the admit card' finds 'All details of the Admit Card (...)'.
    """
    title = re.sub(r"[_\-]+", " ", title).strip() or "Form"
    body = "; ".join(f"{label}: {value}" for label, value in pairs)
    if len(body) > MAX_OVERVIEW_CHARS:
        body = body[:MAX_OVERVIEW_CHARS].rsplit(";", 1)[0]   # cut between fields, not inside one
    # Opens with the question's own words: the reranker scores that far higher (measured).
    return f"What are the details? All details of the {title} ({', '.join(OVERVIEW_WORDS)}): {body}"


def page_field_lines(page, title: str = "") -> List[str]:
    """The field lines for one page, or [] when the page is not a form.

    With a title (the file name) the overview line is added as the last line.
    Never lets a problem in this helper stop an upload: on any error it returns [].
    """
    try:
        pairs = find_pairs(page)
    except Exception:
        return []
    if len(pairs) < MIN_PAIRS:
        return []
    lines = [field_line(label, value) for label, value in pairs]
    if title:
        lines.append(overview_line(title, pairs))
    return lines