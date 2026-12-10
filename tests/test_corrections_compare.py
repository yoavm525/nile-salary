"""Corrections replacing slips, and the EZShift comparison. Invented
names and numbers only."""
import openpyxl
import pymupdf as fitz
import pytest

import ezshift
import splitter
from test_splitter import FONT, _slip_page, pdf  # noqa: F401  (fixture)


@pytest.fixture
def correction(tmp_path):
    if not FONT.exists():
        pytest.skip("needs Arial")
    doc = fitz.open()
    # same worker as Avi in the master file, new net
    _slip_page(doc, "אבי רון", "ישראלי", "222222222", net="650.00")
    _slip_page(doc, "גל", "חדש", "333333333", net="100.00")  # not in master
    path = tmp_path / "fix.pdf"
    doc.save(path)
    return path


def test_net_is_read_from_last_page(pdf):
    slips = splitter.read_slips(pdf)
    assert [s.net for s in slips] == [1283.0, 500.0]


def test_correction_replaces_slip(pdf, correction, tmp_path):
    master = splitter.read_slips(pdf)
    fixes = splitter.read_slips(correction, correction=True)
    slips, extra = splitter.apply_corrections(master, fixes)
    assert [(s.first, s.net, s.correction) for s in slips] == [
        ("דנה", 1283.0, False), ("אבי רון", 650.0, True), ("גל", 100.0, True)]
    assert [s.first for s in extra] == ["גל"]
    out = tmp_path / "out"
    out.mkdir()
    written = splitter.split(pdf, slips, out_dir=out)
    # Avi's file now comes from the correction: 1 page, not the master's 2
    assert [fitz.open(p).page_count for p in written] == [2, 1, 1]
    assert "650.00" in fitz.open(written[1])[0].get_text()


def test_later_correction_wins(pdf, correction):
    master = splitter.read_slips(pdf)
    first = splitter.read_slips(correction, correction=True)
    second = [splitter.Slip(pages=[0], first="אבי רון", last="ישראלי",
                            id_number="222222222", net=700.0, correction=True)]
    slips, _ = splitter.apply_corrections(master, first + second)
    assert slips[1].net == 700.0


def _report(path, month_title, people):
    """people: (name, id, gross). Same quirk as EZShift: the gross sits one
    column right of the 'ברוטו מחושב' header on the total row."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append([f"דוח הכנת שכר : {month_title}\nזמן הפקת הדוח: x"])
    ws.append([""])
    ws.append(["", "", "מספר\nעובד", "יום", "שעות\nעבודה", "סעיפים\nלתשלום",
               "ברוטו\nמחושב"])
    for name, idn, gross in people:
        ws.append([name + " ", idn, "7", ""])
        ws.append(["מלצר/בר ערב", "", "", "4", 10.5])
        ws.append(["סך הכל", "הטיפ שחולק = נטו", "", "4", 10.5,
                   round(gross, 1), 0, gross])
    wb.save(path)
    return path


def test_compare_appends_and_greys(pdf, tmp_path):
    slips = splitter.read_slips(pdf)
    c = ezshift.Comparison()
    r1 = ezshift.read_report(_report(tmp_path / "a.xlsx", "נובמבר 2026",
                                     [("דנה כהן", "111111111", 1282.72)]))
    assert (r1.month, r1.year) == ("11", "2026")
    assert c.add(r1) is None
    lines = c.lines(slips)
    assert [(l.name, l.state) for l in lines] == [
        ("דנה כהן לוי", "rounding"), ("אבי רון ישראלי", "grey")]
    assert lines[0].diff == 0.28

    # a second report with other people is added, the first stays
    r2 = ezshift.read_report(_report(tmp_path / "b.xlsx", "נובמבר 2026",
                                     [("אבי", "222222222", 450.0),
                                      ("זר", "999999999", 10.0)]))
    c.add(r2)
    lines = c.lines(slips)
    assert [(l.name, l.state, l.diff) for l in lines] == [
        ("דנה כהן לוי", "rounding", 0.28), ("אבי רון ישראלי", "differs", 50.0),
        ("זר", "no_slip", None)]


def test_same_export_twice_is_not_added(pdf, tmp_path):
    slips = splitter.read_slips(pdf)
    people = [("דנה כהן", "111111111", 1283.0)]
    c = ezshift.Comparison()
    first = tmp_path / "x1.xlsx"
    c.add(ezshift.read_report(_report(first, "נובמבר 2026", people)))
    dup = c.add(ezshift.read_report(_report(tmp_path / "x2.xlsx", "נובמבר 2026", people)))
    assert dup == first
    assert c.lines(slips)[0].gross == 1283.0
    assert c.lines(slips)[0].state == "same"


def test_worker_split_over_two_reports_is_summed(pdf, tmp_path):
    slips = splitter.read_slips(pdf)
    c = ezshift.Comparison()
    c.add(ezshift.read_report(_report(tmp_path / "bar.xlsx", "נובמבר 2026",
                                      [("דנה", "111111111", 1000.0)])))
    c.add(ezshift.read_report(_report(tmp_path / "kitchen.xlsx", "נובמבר 2026",
                                      [("דנה", "111111111", 283.0)])))
    line = c.lines(slips)[0]
    assert (line.gross, line.state, len(line.reports)) == (1283.0, "same", 2)


def test_id_with_leading_zero_matches():
    slip = splitter.Slip(id_number="026619932")
    row = ezshift.ReportRow(name="x", id_number="26619932", gross=1.0)
    assert slip.key() == row.key()


def test_not_a_report(tmp_path):
    wb = openpyxl.Workbook()
    wb.active.append(["hello"])
    wb.save(tmp_path / "n.xlsx")
    with pytest.raises(ValueError):
        ezshift.read_report(tmp_path / "n.xlsx")


def test_extra_pay_turns_difference_into_match(pdf, tmp_path, monkeypatch):
    monkeypatch.setenv("NILE_SALARY_DATA", str(tmp_path))
    from extras import Extra, Extras
    slips = splitter.read_slips(pdf)
    c = ezshift.Comparison()
    c.add(ezshift.read_report(_report(tmp_path / "a.xlsx", "נובמבר 2026",
                                      [("דנה", "111111111", 983.0),
                                       ("אבי", "222222222", 100.0)])))
    store = Extras()
    assert [l.state for l in c.lines(slips, store, "2026-11")] == ["differs", "differs"]
    store.set(slips[0].key(), Extra(bonus=300))
    store.set(slips[1].key(), Extra(complete_to=500))
    lines = c.lines(slips, store, "2026-11")
    assert [(l.state, l.expected, l.extra_text) for l in lines] == [
        ("same", 1283.0, "+300 bonus"), ("same", 500.0, "to 500")]
