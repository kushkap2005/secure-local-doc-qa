"""
test_form_fields.py - checks for form_fields.py, using small PDFs built on the fly
(no real documents, no personal data).

Run from the project folder:   python src/test_form_fields.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fitz  # PyMuPDF

from form_fields import add_form_fields, find_pairs

PASSED = []


def check(name, condition):
    assert condition, f"FAILED: {name}"
    PASSED.append(name)
    print(f"  ok  {name}")


def new_page():
    doc = fitz.open()
    return doc, doc.new_page(width=595, height=842)


def typed(page):
    return page.get_text("text")


def make_form():
    """Labels are drawn first, values later: the same order as a real admit card."""
    doc, page = new_page()
    rows = [("Name", "Alice Example"), ("Application Number", "12345678"),
            ("Date of Birth", "01-02-2003"), ("Test City", "Springfield"),
            ("Category", "General")]
    for i, (label, _) in enumerate(rows):
        page.insert_text((40, 120 + i * 30), label, fontsize=11)
    for i, (_, value) in enumerate(rows):
        page.insert_text((150, 120 + i * 30), value, fontsize=11)
    return doc, page


def make_paragraphs():
    doc, page = new_page()
    para = ("Retrieval augmented generation finds the passages of your own documents "
            "that are closest to a question and gives only those to the language model, "
            "so the answer comes from the documents and not from memory. ") * 3
    page.insert_textbox(fitz.Rect(40, 60, 555, 400), para, fontsize=11)
    return doc, page


def make_two_columns():
    doc, page = new_page()
    left = ("The left column holds the first half of the article and keeps going for "
            "several lines so that it is clearly a paragraph and not a short label. ") * 2
    right = ("The right column holds the second half of the article and also keeps "
             "going for several lines, just like the left column does here. ") * 2
    page.insert_textbox(fitz.Rect(40, 60, 280, 400), left, fontsize=10)
    page.insert_textbox(fitz.Rect(310, 60, 555, 400), right, fontsize=10)
    return doc, page


def make_slide():
    doc, page = new_page()
    page.insert_text((40, 80), "Hybrid retrieval", fontsize=24)
    for i, bullet in enumerate(["Cosine similarity finds meaning",
                                "BM25 finds exact words",
                                "RRF merges the two rankings"]):
        page.insert_text((60, 140 + i * 28), "- " + bullet, fontsize=14)
    return doc, page


def make_empty():
    doc, page = new_page()
    return doc, page


print("form_fields tests")

# 1. A form: pairs are recovered and the label sits next to its value.
doc, page = make_form()
original = typed(page)
pairs = dict(find_pairs(page))
check("form: five pairs found", len(pairs) == 5)
check("form: Name pairs with its value", pairs.get("Name") == "Alice Example")
check("form: Application Number pairs with its value", pairs.get("Application Number") == "12345678")
result = add_form_fields(page, original)
check("form: 'Name: Alice Example' is now one line", "Name: Alice Example" in result)
check("form: the original text is still there, untouched", result.endswith(original))
doc.close()

# 2. Normal pages are returned exactly as they were.
for name, make in [("paragraphs", make_paragraphs), ("two columns", make_two_columns),
                   ("slide", make_slide), ("empty page", make_empty)]:
    doc, page = make()
    original = typed(page)
    check(f"{name}: no pairs, text unchanged", add_form_fields(page, original) == original)
    doc.close()

# 3. Fewer than three pairs is not a form.
doc, page = new_page()
page.insert_text((40, 100), "Name", fontsize=11)
page.insert_text((150, 100), "Alice", fontsize=11)
page.insert_text((40, 130), "City", fontsize=11)
page.insert_text((150, 130), "Springfield", fontsize=11)
original = typed(page)
check("two pairs only: text unchanged", add_form_fields(page, original) == original)
doc.close()

# 4. A broken page object never stops an upload.
class Broken:
    rect = None
    def get_text(self, *_):
        raise RuntimeError("boom")

check("an error inside the helper returns the original text", add_form_fields(Broken(), "abc") == "abc")

print(f"\nALL PASSED ({len(PASSED)} checks)")