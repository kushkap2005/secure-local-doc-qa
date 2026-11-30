"""
test_form_fields.py - checks for form_fields.py, using small PDFs built on the fly
(no real documents, no personal data).

Run from the project folder:   python src/test_form_fields.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fitz  # PyMuPDF

from form_fields import add_form_fields, field_line, find_pairs, overview_line, page_field_lines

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

# 5. One line per field, with synonyms for labels the table knows.
check("field_line: known label gets synonyms",
      field_line("Name", "Alice") == "What is the name? Name (candidate name, applicant name, who is the candidate, what is the name): Alice")
check("field_line: apostrophes and case are ignored",
      field_line("Candidate\u2019s Name:", "Alice").startswith("What is the candidate\u2019s name? Candidate\u2019s Name (candidate name, applicant name"))
check("field_line: unknown label stays plain", field_line("Hall", "B-12") == "What is the hall? Hall: B-12")

doc, page = make_form()
lines = page_field_lines(page)
check("page_field_lines: five lines for the form", len(lines) == 5)
check("page_field_lines: Name line", "What is the name? Name (candidate name, applicant name, who is the candidate, what is the name): Alice Example" in lines)
check("page_field_lines: Application Number line",
      "What is the application number? Application Number (registration number, application ID): 12345678" in lines)
check("page_field_lines: Date of Birth line", any(l.startswith("What is the date of birth? Date of Birth (DOB, born, birthday, when was the candidate born)") for l in lines))
check("page_field_lines: label without a synonym stays plain", "What is the category? Category: General" in lines)
doc.close()

for name, make in [("paragraphs", make_paragraphs), ("two columns", make_two_columns),
                   ("slide", make_slide), ("empty page", make_empty)]:
    doc, page = make()
    check(f"page_field_lines: {name} gives no lines", page_field_lines(page) == [])
    doc.close()
check("page_field_lines: an error inside returns []", page_field_lines(Broken()) == [])

# 6. The overview line (for broad questions).
doc, page = make_form()
with_title = page_field_lines(page, "Admit_Card")
check("overview: one extra line when a title is given", len(with_title) == 6)
check("overview: no title, no overview line", len(page_field_lines(page)) == 5)
last = with_title[-1]
check("overview: starts with the title and the broad words",
      last.startswith("What are the details? All details of the Admit Card (summary, all fields"))
check("overview: holds every field as plain 'Label: value'",
      "Name: Alice Example" in last and "Application Number: 12345678" in last
      and "Date of Birth: 01-02-2003" in last)
doc.close()
long_pairs = [(f"Field {i}", "x" * 100) for i in range(40)]
long_line = overview_line("Big Form", long_pairs)
check("overview: a very long form is cut between fields, not inside one",
      len(long_line) < 1700 and long_line.endswith("x" * 100))
check("overview: empty title falls back to 'Form'", overview_line("", [("A", "1")]).startswith("What are the details? All details of the Form ("))
for name, make in [("paragraphs", make_paragraphs), ("slide", make_slide)]:
    doc, page = make()
    check(f"overview: {name} still gives no lines", page_field_lines(page, "Some File") == [])
    doc.close()

# 7. Labels from a real admit card get the words people ask with.
check("label with slash and spaces is matched in the table",
      "when should I report" in field_line("Reporting/ Entry time at Centre", "08:00 AM"))
check("Test Times and Session carries 'shift'",
      "shift" in field_line("Test Times and Session", "09:00 AM - 12:00 PM"))
check("the question prefix is added to every field",
      all(field_line(l, "x").startswith("What is the ") for l in ["Name", "PwD", "Anything Else"]))

print(f"\nALL PASSED ({len(PASSED)} checks)")