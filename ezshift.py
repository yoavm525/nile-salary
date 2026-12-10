"""Reads EZShift's "salary report" xlsx (דוח הכנת שכר) and compares its
"ברוטו מחושב" per worker with the net pay ("נטו לתשלום") on the payslips.

Report layout (one sheet): row 1 holds the title "דוח הכנת שכר : <month>
<year>", row 3 the column headers. Each worker is a name row (name in
column A, ID number in B, worker number in C), then a row per shift type,
then a "סך הכל" (total) row.

The total rows have one more cell than the header row: under the
"ברוטו מחושב" header the total row holds the "סעיפים לתשלום" amount (usually
0), and the real gross is in the next column. This was checked on the
November 2026 report: that next column always equals hourly pay + travel +
recovery pay + tips, for every worker. So the gross is read from the column
right after the header, falling back to the header column itself if that
cell is empty.

A worker can be spread over several reports (e.g. one per department), so
amounts from different report files are added up. Loading the same file
again replaces what it gave before, and a file whose rows are exactly the
same as an already loaded file is taken as the same report exported twice
(EZShift puts a timestamp in each export's name) and is not added.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl

from extras import Extra, Extras
from splitter import Slip, clean_name, to_number

HEBREW_MONTHS = ["ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני", "יולי",
                 "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר"]
ROUNDING = 1.0   # differences under 1 ₪ are shown as rounding


@dataclass
class ReportRow:
    name: str
    id_number: str
    gross: float | None

    def key(self) -> str:
        if self.id_number:
            return "id:" + self.id_number.lstrip("0")
        return "name:" + clean_name(self.name)


@dataclass
class Report:
    path: Path
    month: str = ""   # "MM", empty when the title can't be read
    year: str = ""
    rows: list[ReportRow] = field(default_factory=list)


def _text(v) -> str:
    return "" if v is None else re.sub(r"\s+", " ", str(v)).strip()


def read_report(path: str | Path) -> Report:
    path = Path(path)
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        ws = wb.worksheets[0]
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()
    report = Report(path)

    for r in rows[:3]:
        title = _text(r[0] if r else "")
        for i, m in enumerate(HEBREW_MONTHS):
            hit = re.search(m + r"\s+(\d{4})", title)
            if hit:
                report.month, report.year = f"{i + 1:02d}", hit.group(1)
                break
        if report.month:
            break

    header_i = col = None
    for i, r in enumerate(rows):
        for j, v in enumerate(r):
            if _text(v) == "ברוטו מחושב":
                header_i, col = i, j
                break
        if col is not None:
            break
    if col is None:
        raise ValueError("No 'ברוטו מחושב' column in this file - "
                         "is it an EZShift salary report?")

    current: ReportRow | None = None
    for r in rows[header_i + 1:]:
        a = _text(r[0] if r else "")
        b = _text(r[1] if len(r) > 1 else "")
        if a == "סך הכל":
            if current is not None:
                after = to_number(r[col + 1]) if len(r) > col + 1 else None
                current.gross = after if after is not None else \
                    to_number(r[col] if len(r) > col else None)
                report.rows.append(current)
            current = None
        elif a and re.fullmatch(r"\d{5,9}", b):
            current = ReportRow(name=a, id_number=b, gross=None)
    return report


@dataclass
class Line:
    """One row of the comparison table."""
    name: str
    id_number: str
    net: float | None = None         # slip
    gross: float | None = None       # EZShift, summed over reports
    reports: list[str] = field(default_factory=list)
    on_slip: bool = True
    key: str = ""
    extra: Extra | None = None       # bonus / top-up / one-offs
    month: str = ""                  # "YYYY-MM", for one-offs

    @property
    def in_report(self) -> bool:
        return bool(self.reports)

    @property
    def expected(self) -> float | None:
        """What the slip should say: EZShift's gross plus extra pay."""
        if self.gross is None:
            return None
        if self.extra is None:
            return self.gross
        return self.extra.expected(self.gross, self.month)

    @property
    def extra_text(self) -> str:
        return self.extra.describe(self.month) if self.extra else ""

    @property
    def diff(self) -> float | None:
        if self.net is None or self.expected is None:
            return None
        return round(self.net - self.expected, 2)

    @property
    def state(self) -> str:
        """grey / same / rounding / differs / no_slip / missing"""
        if not self.in_report:
            return "grey"
        if not self.on_slip:
            return "no_slip"
        if self.diff is None:
            return "missing"
        if self.diff == 0:
            return "same"
        if abs(self.diff) < ROUNDING:
            return "rounding"
        return "differs"


class Comparison:
    """Keeps the loaded reports; rebuilds the table against the slips."""

    def __init__(self):
        self.reports: dict[Path, Report] = {}   # in load order

    def add(self, report: Report) -> Path | None:
        """Load a report. Returns the already loaded file it duplicates
        (then nothing is added), else None."""
        same = sorted((r.key(), r.gross) for r in report.rows)
        for path, other in self.reports.items():
            if path != report.path and \
                    sorted((r.key(), r.gross) for r in other.rows) == same:
                return path
        self.reports.pop(report.path, None)     # same file again: replace
        self.reports[report.path] = report
        return None

    def months(self) -> set[tuple[str, str]]:
        return {(r.month, r.year) for r in self.reports.values() if r.month}

    def lines(self, slips: list[Slip], extras: Extras | None = None,
              month: str = "") -> list[Line]:
        """month: "YYYY-MM" of the payslips, for one-off extras."""
        def extra(k):
            return extras.get(k) if extras else None

        gross: dict[str, float] = {}
        names: dict[str, ReportRow] = {}
        files: dict[str, list[str]] = {}
        for rep in self.reports.values():
            for row in rep.rows:
                k = row.key()
                names.setdefault(k, row)
                files.setdefault(k, []).append(rep.path.name)
                if row.gross is not None:
                    gross[k] = gross.get(k, 0.0) + row.gross

        out = []
        on_slip = set()
        for s in slips:
            k = s.key()
            on_slip.add(k)
            out.append(Line(name=f"{s.first} {s.last}".strip(),
                            id_number=s.id_number, net=s.net,
                            gross=gross.get(k), reports=files.get(k, []),
                            key=k, extra=extra(k), month=month))
        for k, row in names.items():             # in a report, no slip
            if k not in on_slip:
                out.append(Line(name=row.name, id_number=row.id_number,
                                gross=gross.get(k), reports=files.get(k, []),
                                on_slip=False, key=k, extra=extra(k),
                                month=month))
        return out
