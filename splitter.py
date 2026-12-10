"""Splits the accountant's combined payslip PDF into one PDF per worker.

The accountant's file (made by the payroll program "שיקלולית") holds every
worker's slip, one after the other. Each slip page has a header row of
labels (מס' עובד, מחלקה, שם עובד, תעודת זהות ...) and the values on the row
right under it. The name sits there as two separate pieces of text: the
right-hand piece is the last name and the left-hand piece is the first
name (either may have several words, e.g. "לילי מיכאלה" or
"בר און אבולעפיה"). The month is printed as MM/YYYY next to
"תלוש משכורת לחודש".

Pages are grouped into slips by ID number (תעודת זהות), so a slip that
runs over two pages stays in one file. A page where no name can be read
is attached to the slip before it; if there is none, it becomes its own
file named after its page number so nothing is ever lost.

Output files go next to the input file and are named
"YYYY_MM_First_Last.pdf".
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf as fitz

MONTH_RE = re.compile(r"(\d{2})/(\d{4})")
ID_RE = re.compile(r"\d{5,9}")
# Characters Windows does not allow in file names, and what to use instead.
_BAD_CHARS = {'"': "״", "/": "-", "\\": "-", ":": "-", "*": "", "?": "",
              "<": "", ">": "", "|": "-"}


@dataclass
class Slip:
    pages: list[int] = field(default_factory=list)  # 0-based page numbers
    first: str = ""
    last: str = ""
    id_number: str = ""
    month: str = ""   # "MM"
    year: str = ""    # "YYYY"

    @property
    def found(self) -> bool:
        return bool(self.first or self.last)

    def file_name(self) -> str:
        year = self.year or "0000"
        month = self.month or "00"
        if self.found:
            parts = [p for p in (self.first, self.last) if p]
        else:
            parts = [f"page_{self.pages[0] + 1}"]
        return clean_name("_".join([year, month, *parts])) + ".pdf"


def clean_name(text: str) -> str:
    for bad, good in _BAD_CHARS.items():
        text = text.replace(bad, good)
    text = text.replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip(" .")


def _spans(page: fitz.Page):
    """Every piece of text on the page with its box: (x0, y0, x1, y1, text)."""
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                text = span["text"].replace("\xa0", " ").strip()
                if text:
                    yield (*span["bbox"], text)


def _find_label(spans, label: str):
    """Box of a header label (e.g. "שם עובד"), matched as a whole piece of
    text with spaces evened out."""
    for x0, y0, x1, y1, text in spans:
        if re.sub(r"\s+", " ", text) == label:
            return (x0, y0, x1, y1)
    return None


def read_page(page: fitz.Page) -> Slip:
    """What one page says: name, ID, month. Empty fields when not found."""
    spans = list(_spans(page))
    slip = Slip()

    for x0, y0, x1, y1, text in spans:
        m = MONTH_RE.fullmatch(text)
        if m and 1 <= int(m.group(1)) <= 12:
            slip.month, slip.year = m.group(1), m.group(2)
            break

    name_label = _find_label(spans, "שם עובד")
    id_label = _find_label(spans, "תעודת זהות")
    if not name_label:
        return slip
    # "מחלקה" appears twice (also in "תת מחלקה"); take the one just to the
    # right of the name label.
    depts = [s for s in spans if s[4] == "מחלקה" and s[0] > name_label[2]
             and abs(s[1] - name_label[1]) < 3]
    dept_label = min(depts, key=lambda s: s[0]) if depts else None
    top = name_label[3]          # values start just under the labels
    row = [s for s in spans if top < s[1] < top + 10]

    # The name lies between the ID column (left) and the department
    # column (right).
    left = id_label[2] if id_label else name_label[0] - 80
    right = dept_label[0] if dept_label else name_label[2] + 80
    pieces = [s for s in row
              if s[0] > left and s[2] < right and not re.search(r"\d", s[4])]
    pieces.sort(key=lambda s: s[2], reverse=True)   # right to left
    if pieces:
        slip.last = pieces[0][4]
        slip.first = " ".join(p[4] for p in pieces[1:])

    if id_label:
        for s in row:
            if s[0] < id_label[2] + 15 and s[2] > id_label[0] - 15 \
                    and ID_RE.fullmatch(s[4]):
                slip.id_number = s[4]
                break
    return slip


def read_slips(pdf_path: str | Path) -> list[Slip]:
    slips: list[Slip] = []
    with fitz.open(pdf_path) as doc:
        for i, page in enumerate(doc):
            info = read_page(page)
            prev = slips[-1] if slips else None
            same_person = prev and info.found and info.id_number \
                and info.id_number == prev.id_number
            if prev and (not info.found or same_person):
                prev.pages.append(i)
                continue
            info.pages = [i]
            slips.append(info)
    # A slip without a month borrows it from the rest of the file.
    months = [(s.month, s.year) for s in slips if s.month]
    if months:
        common = max(set(months), key=months.count)
        for s in slips:
            if not s.month:
                s.month, s.year = common
    return slips


def plan_names(slips: list[Slip]) -> list[str]:
    """File names for the slips, made unique when two would collide."""
    names, seen = [], {}
    for s in slips:
        name = s.file_name()
        key = name.lower()
        if key in seen:
            seen[key] += 1
            name = name[:-4] + f" ({seen[key]}).pdf"
        else:
            seen[key] = 1
        names.append(name)
    return names


PNG_DPI = 200   # sharp enough to read on a phone, ~0.5 MB a page


def png_names(slip: Slip, name: str) -> list[str]:
    """PNG file names for one slip: one per page; pages after the first get
    "_p2", "_p3"... added."""
    stem = name[:-4] if name.lower().endswith(".pdf") else name
    return [stem + (f"_p{i + 1}" if i else "") + ".png"
            for i in range(len(slip.pages))]


def output_names(slips: list[Slip], names: list[str],
                 png: bool = False) -> list[str]:
    """Every file name split() will write, in order."""
    out = []
    for slip, name in zip(slips, names):
        out.append(name)
        if png:
            out.extend(png_names(slip, name))
    return out


def split(pdf_path: str | Path, slips: list[Slip] | None = None,
          names: list[str] | None = None,
          out_dir: str | Path | None = None,
          png: bool = False) -> list[Path]:
    """Write one PDF per slip next to the input file (or into out_dir),
    named by `names` (default: plan_names). With png=True each slip's
    pages are also saved as PNG pictures beside it. Existing files with
    the same name are replaced."""
    pdf_path = Path(pdf_path)
    out_dir = Path(out_dir) if out_dir else pdf_path.parent
    slips = slips if slips is not None else read_slips(pdf_path)
    names = names if names is not None else plan_names(slips)
    written = []
    with fitz.open(pdf_path) as doc:
        for slip, name in zip(slips, names):
            part = fitz.open()
            for p in slip.pages:
                part.insert_pdf(doc, from_page=p, to_page=p)
            target = out_dir / name
            part.save(target, garbage=3, deflate=True)
            part.close()
            written.append(target)
            if png:
                for p, png_name in zip(slip.pages, png_names(slip, name)):
                    pic = out_dir / png_name
                    doc[p].get_pixmap(dpi=PNG_DPI).save(pic)
                    written.append(pic)
    return written
