"""Splits the accountant's combined payslip PDF into one PDF per worker.

The accountant's file (made by the payroll program "שיקלולית") holds every
worker's slip, one after the other. Each slip page has a header row of
labels (מס' עובד, מחלקה, שם עובד, תעודת זהות ...) and the values on the row
right under it. The name sits there as two separate pieces of text: the
right-hand piece is the last name and the left-hand piece is the first
name (either may have several words, e.g. "לילי מיכאלה" or
"בר און אבולעפיה"). The month is printed as MM/YYYY next to
"תלוש משכורת לחודש".

A correction file from the accountant (one or more slips, same layout)
replaces that worker's slip from the combined file: see apply_corrections.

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
    net: float | None = None          # "נטו לתשלום"
    source: Path | None = None        # the PDF the pages come from
    correction: bool = False          # came from a correction file

    def key(self) -> str:
        """Who this slip belongs to: the ID number without leading zeros,
        or the name when the ID could not be read."""
        if self.id_number:
            return "id:" + self.id_number.lstrip("0")
        return "name:" + clean_name(f"{self.first} {self.last}")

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


def to_number(text) -> float | None:
    """'1,283.00' -> 1283.0; None when it is not a number."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)
    t = str(text).replace(",", "").replace("₪", "").strip()
    try:
        return float(t)
    except ValueError:
        return None


def _read_net(spans) -> float | None:
    """The amount printed just left of the "נטו לתשלום" label."""
    label = _find_label(spans, "נטו לתשלום")
    if not label:
        return None
    mid = (label[1] + label[3]) / 2
    nums = [s for s in spans
            if s[2] <= label[0] + 1 and abs((s[1] + s[3]) / 2 - mid) < 6
            and to_number(s[4]) is not None]
    if not nums:
        return None
    nearest = max(nums, key=lambda s: s[2])
    return to_number(nearest[4])


def read_page(page: fitz.Page) -> Slip:
    """What one page says: name, ID, month, net pay. Empty fields when not
    found."""
    spans = list(_spans(page))
    slip = Slip()
    slip.net = _read_net(spans)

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


def read_slips(pdf_path: str | Path, correction: bool = False) -> list[Slip]:
    pdf_path = Path(pdf_path)
    slips: list[Slip] = []
    with fitz.open(pdf_path) as doc:
        for i, page in enumerate(doc):
            info = read_page(page)
            prev = slips[-1] if slips else None
            same_person = prev and info.found and info.id_number \
                and info.id_number == prev.id_number
            if prev and (not info.found or same_person):
                prev.pages.append(i)
                if info.net is not None:      # the total is on the last page
                    prev.net = info.net
                continue
            info.pages = [i]
            info.source = pdf_path
            info.correction = correction
            slips.append(info)
    # A slip without a month borrows it from the rest of the file.
    months = [(s.month, s.year) for s in slips if s.month]
    if months:
        common = max(set(months), key=months.count)
        for s in slips:
            if not s.month:
                s.month, s.year = common
    return slips


def apply_corrections(master: list[Slip], corrections: list[Slip]
                      ) -> tuple[list[Slip], list[Slip]]:
    """The master slips with each corrected worker's slip swapped for the
    correction (matched by ID number, else by name). A later correction for
    the same worker wins over an earlier one. Corrections for workers not
    in the master file are added at the end.
    Returns (slips, corrections that matched nobody in the master)."""
    latest: dict[str, Slip] = {}
    for c in corrections:
        latest[c.key()] = c
    used = set()
    result = []
    for s in master:
        c = latest.get(s.key())
        if c is not None:
            result.append(c)
            used.add(s.key())
        else:
            result.append(s)
    extra = [c for k, c in latest.items() if k not in used]
    return result + extra, extra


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
                 png: bool = False, pdf: bool = True) -> list[str]:
    """Every file name split() will write, in order."""
    out = []
    for slip, name in zip(slips, names):
        if pdf:
            out.append(name)
        if png:
            out.extend(png_names(slip, name))
    return out


def split(pdf_path: str | Path, slips: list[Slip] | None = None,
          names: list[str] | None = None,
          out_dir: str | Path | None = None,
          png: bool = False, pdf: bool = True) -> list[Path]:
    """Write one PDF per slip next to the input file (or into out_dir),
    named by `names` (default: plan_names). A name may include a
    subfolder ("שחורי/2026_11_x.pdf"); missing folders are created.
    pdf / png choose what is written: the slip as a PDF, and/or each of its
    pages as a PNG picture (same name, .png). Existing files with the same
    name are replaced."""
    pdf_path = Path(pdf_path)
    out_dir = Path(out_dir) if out_dir else pdf_path.parent
    slips = slips if slips is not None else read_slips(pdf_path)
    names = names if names is not None else plan_names(slips)
    written = []
    docs: dict[Path, fitz.Document] = {}   # master + correction files
    try:
        for slip, name in zip(slips, names):
            src = Path(slip.source) if slip.source else pdf_path
            if src not in docs:
                docs[src] = fitz.open(src)
            doc = docs[src]
            target = out_dir / name      # name may start with a subfolder
            target.parent.mkdir(parents=True, exist_ok=True)
            if pdf:
                part = fitz.open()
                for p in slip.pages:
                    part.insert_pdf(doc, from_page=p, to_page=p)
                part.save(target, garbage=3, deflate=True)
                part.close()
                written.append(target)
            if png:
                for p, png_name in zip(slip.pages, png_names(slip, name)):
                    pic = out_dir / png_name
                    doc[p].get_pixmap(dpi=PNG_DPI).save(pic)
                    written.append(pic)
    finally:
        for d in docs.values():
            d.close()
    return written
