"""Tests on a made-up payslip PDF laid out like the accountant's (labels
row, values row under it). Names here are invented."""
from pathlib import Path

import pymupdf as fitz
import pytest

import splitter

FONT = Path(r"C:\Windows\Fonts\arial.ttf")


def _put(page, x_right, y, text, size=8):
    """Write text so it ends at x_right (the real slips are right-aligned).
    PyMuPDF stores the letters as given, so Hebrew is passed reversed to
    end up stored in reading order like the accountant's file. Pieces on
    one row get different font sizes so they stay separate pieces of
    text, as they are in the real file."""
    if any("\u0590" <= ch <= "\u05ff" for ch in text):
        text = text[::-1]
    font = fitz.Font(fontfile=str(FONT))
    width = font.text_length(text, fontsize=size)
    page.insert_text((x_right - width, y), text, fontsize=size,
                     fontname="arial", fontfile=str(FONT))


def _slip_page(doc, first, last, idn, month="11/2026", net=None):
    page = doc.new_page(width=583, height=830)
    _put(page, 261, 105, month)
    _put(page, 511, 139, "מחלקה")
    _put(page, 413, 139, "שם עובד")
    _put(page, 311, 139, "תעודת זהות")
    _put(page, 248, 139, "תת מחלקה")
    if first or last:
        _put(page, 503, 153, "0", size=7)
        _put(page, 470, 153, last, size=8)
        _put(page, 390, 153, first, size=8.5)
        _put(page, 321, 153, idn, size=7.5)
    _put(page, 360, 164, "שעות עבודה")
    if net is not None:
        _put(page, 132, 634, "נטו לתשלום", size=8)
        _put(page, 81, 634, net, size=9)
    return page


@pytest.fixture
def pdf(tmp_path):
    if not FONT.exists():
        pytest.skip("needs Arial")
    doc = fitz.open()
    _slip_page(doc, "דנה", "כהן לוי", "111111111")
    _slip_page(doc, "דנה", "כהן לוי", "111111111",       # 2nd page, same person
               net="1,283.00")
    _slip_page(doc, "אבי רון", "ישראלי", "222222222", net="500.00")
    _slip_page(doc, "", "", "")                          # no name: joins previous
    path = tmp_path / "all.pdf"
    doc.save(path)
    return path


def test_reads_names_and_groups_pages(pdf):
    slips = splitter.read_slips(pdf)
    assert [s.pages for s in slips] == [[0, 1], [2, 3]]
    assert (slips[0].first, slips[0].last) == ("דנה", "כהן לוי")
    assert (slips[1].first, slips[1].last) == ("אבי רון", "ישראלי")
    assert splitter.plan_names(slips) == [
        "2026_11_דנה_כהן לוי.pdf", "2026_11_אבי רון_ישראלי.pdf"]


def test_split_writes_next_to_input(pdf):
    written = splitter.split(pdf)
    assert [p.name for p in written] == [
        "2026_11_דנה_כהן לוי.pdf", "2026_11_אבי רון_ישראלי.pdf"]
    assert all(p.parent == pdf.parent for p in written)
    assert [fitz.open(p).page_count for p in written] == [2, 2]


def test_split_with_png(pdf):
    written = splitter.split(pdf, png=True)
    assert [p.name for p in written] == [
        "2026_11_דנה_כהן לוי.pdf", "2026_11_דנה_כהן לוי.png",
        "2026_11_דנה_כהן לוי_p2.png",
        "2026_11_אבי רון_ישראלי.pdf", "2026_11_אבי רון_ישראלי.png",
        "2026_11_אבי רון_ישראלי_p2.png"]
    pic = fitz.Pixmap(str(written[1]))
    assert pic.width > 1000          # rendered at print-like sharpness
    slips = splitter.read_slips(pdf)
    names = splitter.plan_names(slips)
    assert splitter.output_names(slips, names, png=True) == [p.name for p in written]
    assert splitter.output_names(slips, names) == [names[0], names[1]]


def test_same_name_gets_a_number():
    a = splitter.Slip(pages=[0], first="דנה", last="כהן", month="11", year="2026")
    b = splitter.Slip(pages=[1], first="דנה", last="כהן", month="11", year="2026")
    assert splitter.plan_names([a, b]) == [
        "2026_11_דנה_כהן.pdf", "2026_11_דנה_כהן (2).pdf"]


def test_unreadable_page_named_by_page_number():
    s = splitter.Slip(pages=[4], month="11", year="2026")
    assert s.file_name() == "2026_11_page_5.pdf"


def test_clean_name_removes_bad_characters():
    assert splitter.clean_name('a/b:c*d?"e') == "a-b-cd״e"
