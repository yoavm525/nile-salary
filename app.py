"""Nile Salary: split the accountant's combined payslip PDF into one file
per worker, saved next to the original and named YYYY_MM_First_Last.pdf,
and check the slips' net pay against EZShift's salary reports.

Tab "Split payslips": open the combined PDF (or drop it onto the program's
icon), optionally add correction PDFs from the accountant (a correction
becomes the only slip used for that worker), then split.

Tab "Compare with EZShift": load one or more EZShift salary reports (xlsx);
each worker's "נטו לתשלום" is compared with the report's "ברוטו מחושב".
Workers in no loaded report stay grey; more reports add to the list.
Double-click a worker there to set pay EZShift doesn't know about (a set
bonus, a salary completed to an amount, or money for this month only), so
it is expected instead of shown as a difference.

Tab "Divisions": make categories (שחורי, אוגנדה, ...) and sort the workers
into them. When splitting, each worker's files go into the subfolder of
their division; workers without one stay in the main folder.
"""
from __future__ import annotations

import os
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import days
import divisions
import extras
import ezshift
import nile_manager
import splitter

VERSION = "0.6.1"
TITLE = "Nile Salary"


def asset(name: str) -> Path:
    """A file from assets/, also inside the one-file exe."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    return base / "assets" / name


def money(v: float | None) -> str:
    return "" if v is None else f"{v:,.2f}"


class App(tk.Tk):
    def __init__(self, start_file: str | None = None):
        super().__init__()
        self.title(f"{TITLE} {VERSION}")
        self._set_icon()
        self.geometry("1080x660")
        self.minsize(640, 420)
        self.pdf: Path | None = None
        self.main_slips: list[splitter.Slip] = []
        self.corrections: list[splitter.Slip] = []
        self.correction_files: list[Path] = []
        self.slips: list[splitter.Slip] = []      # master with corrections
        self.names: list[str] = []
        self.custom_names: dict[str, str] = {}    # slip key -> typed name
        self.comparison = ezshift.Comparison()
        self.lines: list[ezshift.Line] = []
        try:
            self.extras = extras.Extras()
        except Exception as e:   # damaged file: start empty, don't overwrite it
            messagebox.showwarning(TITLE, f"Could not read the saved extra pay:\n{e}")
            self.extras = extras.Extras(extras.data_dir() / "workers (new).json")
        try:
            self.divisions = divisions.Divisions()
        except Exception as e:
            messagebox.showwarning(TITLE, f"Could not read the saved divisions:\n{e}")
            self.divisions = divisions.Divisions(extras.data_dir() / "divisions (new).json")
        self.div_rows: list[tuple[str, str, str]] = []   # (key, name, id) shown

        tabs = ttk.Notebook(self)
        tabs.pack(fill="both", expand=True, padx=6, pady=6)
        self.split_tab = ttk.Frame(tabs)
        self.compare_tab = ttk.Frame(tabs)
        self.div_tab = ttk.Frame(tabs)
        self.days_tab = ttk.Frame(tabs)
        tabs.add(self.split_tab, text="Split payslips")
        tabs.add(self.compare_tab, text="Compare with EZShift")
        tabs.add(self.div_tab, text="Divisions")
        tabs.add(self.days_tab, text="Daily hours")
        self._build_split_tab(self.split_tab)
        self._build_compare_tab(self.compare_tab)
        self._build_div_tab(self.div_tab)
        self.fill_divisions()
        self.day_settings = days.Settings()
        self.month_data: dict | None = None
        self.day_list: list[days.Day] = []
        self.day_rows: dict[str, days.Shift] = {}
        self._build_days_tab(self.days_tab)

        if start_file:
            self.after(100, lambda: self.load(Path(start_file)))

    def _set_icon(self):
        """Logo in the title bar and taskbar, for every window. The big
        picture is given too, so the taskbar doesn't stretch the 16 px one."""
        try:
            self.iconbitmap(default=str(asset("nile-salary.ico")))
        except tk.TclError:
            pass
        try:
            big = tk.PhotoImage(file=str(asset("icon-256.png")))
            self._icons = [big, big.subsample(4), big.subsample(8)]  # keep refs
            self.iconphoto(True, *self._icons)
        except tk.TclError:
            pass

    # ---- layout ----------------------------------------------------------
    @staticmethod
    def _table(parent, columns):
        """columns: (id, heading, width, anchor, stretch)"""
        frame = ttk.Frame(parent, padding=(10, 0))
        frame.pack(fill="both", expand=True)
        table = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings")
        for cid, head, width, anchor, stretch in columns:
            table.heading(cid, text=head)
            table.column(cid, width=width, anchor=anchor, stretch=stretch)
        bar = ttk.Scrollbar(frame, orient="vertical", command=table.yview)
        table.configure(yscrollcommand=bar.set)
        table.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        return table

    def _build_split_tab(self, tab):
        top = ttk.Frame(tab, padding=(10, 10, 10, 4))
        top.pack(fill="x")
        ttk.Button(top, text="Open payslips PDF…", command=self.choose).pack(side="left")
        self.file_label = ttk.Label(top, text="No file chosen yet", foreground="#555")
        self.file_label.pack(side="left", padx=10)

        fix = ttk.Frame(tab, padding=(10, 0, 10, 8))
        fix.pack(fill="x")
        self.fix_btn = ttk.Button(fix, text="Add correction PDF…",
                                  command=self.add_corrections, state="disabled")
        self.fix_btn.pack(side="left")
        self.clear_fix_btn = ttk.Button(fix, text="Remove corrections",
                                        command=self.clear_corrections, state="disabled")
        self.clear_fix_btn.pack(side="left", padx=6)
        self.fix_label = ttk.Label(fix, text="No corrections", foreground="#555")
        self.fix_label.pack(side="left", padx=4)

        self.table = self._table(tab, [
            ("pages", "Page", 60, "center", False),
            ("name", "Worker", 200, "e", True),
            ("division", "Division (folder)", 110, "center", False),
            ("source", "From", 170, "w", False),
            ("file", "File name (double-click to change)", 380, "w", True)])
        self.table.tag_configure("missing", background="#ffe0e0")
        self.table.tag_configure("corrected", background="#dfeeff")
        self.table.bind("<Double-1>", self.rename)

        bottom = ttk.Frame(tab, padding=10)
        bottom.pack(fill="x")
        self.open_btn = ttk.Button(bottom, text="Open folder", command=self.open_folder,
                                   state="disabled")
        self.open_btn.pack(side="right")
        self.split_btn = ttk.Button(bottom, text="Split into files", command=self.split,
                                    state="disabled")
        self.split_btn.pack(side="right", padx=8)
        # Packed right to left: [PDF] [PNG] [Split] [Open folder]
        self.png_var = tk.BooleanVar(value=False)
        self.pdf_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(bottom, text="PNG", variable=self.png_var).pack(side="right")
        ttk.Checkbutton(bottom, text="PDF", variable=self.pdf_var
                        ).pack(side="right", padx=(0, 6))
        # Packed last so a long message never squeezes the buttons.
        self.status = ttk.Label(bottom, text="")
        self.status.pack(side="left", fill="x", expand=True)

    def _build_compare_tab(self, tab):
        top = ttk.Frame(tab, padding=(10, 10, 10, 8))
        top.pack(fill="x")
        ttk.Button(top, text="Load EZShift report…", command=self.load_reports
                   ).pack(side="left")
        self.clear_rep_btn = ttk.Button(top, text="Remove reports",
                                        command=self.clear_reports, state="disabled")
        self.clear_rep_btn.pack(side="left", padx=6)
        self.rep_label = ttk.Label(top, text="No reports loaded", foreground="#555")
        self.rep_label.pack(side="left", padx=4)

        self.ctable = self._table(tab, [
            ("name", "Worker", 190, "e", True),
            ("id", "ID", 90, "center", False),
            ("net", "נטו לתשלום (slip)", 120, "e", False),
            ("gross", "ברוטו מחושב (EZShift)", 140, "e", False),
            ("extra", "Extra pay (double-click)", 170, "w", False),
            ("diff", "Difference", 90, "e", False),
            ("note", "", 200, "w", True)])
        self.ctable.bind("<Double-1>", self.edit_extra)
        self.ctable.tag_configure("grey", foreground="#a0a0a0")
        self.ctable.tag_configure("same", background="#e3f6e3")
        self.ctable.tag_configure("rounding", background="#fff6cc")
        self.ctable.tag_configure("differs", background="#ffd6d6")
        self.ctable.tag_configure("no_slip", background="#ffe4c4")
        self.ctable.tag_configure("missing", background="#ffe4c4")

        bottom = ttk.Frame(tab, padding=10)
        bottom.pack(fill="x")
        self.cstatus = ttk.Label(bottom, text="Open the payslips PDF on the first tab, "
                                 "then load EZShift reports here.")
        self.cstatus.pack(side="left", fill="x", expand=True)

    # ---- split tab -------------------------------------------------------
    def choose(self):
        start = self.pdf.parent if self.pdf else Path.home() / "Documents"
        path = filedialog.askopenfilename(
            title="Choose the accountant's payslips PDF",
            initialdir=start, filetypes=[("PDF files", "*.pdf *.PDF")])
        if path:
            self.load(Path(path))

    def load(self, path: Path):
        try:
            slips = splitter.read_slips(path)
        except Exception as e:  # unreadable / not a PDF
            messagebox.showerror(TITLE, f"Could not read this file:\n{e}")
            return
        had_fixes = bool(self.corrections)
        self.pdf, self.main_slips = path, slips
        self.corrections, self.correction_files = [], []
        self.custom_names = {}
        self.file_label.config(text=str(path), foreground="black")
        self.split_btn.config(state="normal" if slips else "disabled")
        self.open_btn.config(state="normal")
        self.fix_btn.config(state="normal")
        self.recompute()
        if had_fixes:
            messagebox.showinfo(TITLE, "A new payslips file was opened, so the "
                                "corrections were removed. Add them again if needed.")

    def add_corrections(self):
        paths = filedialog.askopenfilenames(
            title="Choose correction PDFs from the accountant",
            initialdir=self.pdf.parent if self.pdf else Path.home(),
            filetypes=[("PDF files", "*.pdf *.PDF")])
        problems = []
        for p in map(Path, paths):
            if self.pdf and p.resolve() == self.pdf.resolve():
                problems.append(f"{p.name}: this is the main payslips file")
                continue
            try:
                fixes = splitter.read_slips(p, correction=True)
            except Exception as e:
                problems.append(f"{p.name}: could not read it ({e})")
                continue
            if not any(f.found for f in fixes):
                problems.append(f"{p.name}: no payslip with a name found")
                continue
            if p in self.correction_files:   # same file again: replace
                self.corrections = [c for c in self.corrections if c.source != p]
                self.correction_files.remove(p)
            self.corrections += [f for f in fixes if f.found]
            self.correction_files.append(p)
            month = self._main_month()
            other = {(f.month, f.year) for f in fixes if f.month} - {month}
            if month[0] and other:
                problems.append(f"{p.name}: is for {self._fmt_month(*sorted(other)[0])}, "
                                f"the main file is {self._fmt_month(*month)}")
        if paths:
            self.recompute()
        if problems:
            messagebox.showwarning(TITLE, "\n".join(problems))

    def clear_corrections(self):
        self.corrections, self.correction_files = [], []
        self.recompute()

    def recompute(self):
        """Apply corrections, name files, refresh both tabs."""
        self.slips, extra = splitter.apply_corrections(self.main_slips, self.corrections)
        names = splitter.plan_names(self.slips)
        self.names = [self.custom_names.get(s.key(), n) for s, n in zip(self.slips, names)]
        self._extra_count = len(extra)
        self.fill_table(len(extra))
        n = len(self.correction_files)
        self.fix_label.config(
            text=("No corrections" if not n else
                  f"{n} correction file{'s' if n > 1 else ''}: "
                  + ", ".join(p.name for p in self.correction_files)),
            foreground="#555" if not n else "black")
        self.clear_fix_btn.config(state="normal" if n else "disabled")
        self.fill_compare()
        self.fill_divisions()

    def fill_table(self, extra: int = 0):
        self.table.delete(*self.table.get_children())
        missing = replaced = 0
        for i, (slip, name) in enumerate(zip(self.slips, self.names)):
            pages = ", ".join(str(p + 1) for p in slip.pages)
            who = f"{slip.first} {slip.last}".strip() or "name not found"
            if slip.correction:
                source, tags = f"correction: {slip.source.name}", ("corrected",)
                replaced += 1
            else:
                source, tags = "main file", ()
            if not slip.found:
                tags = ("missing",)
                missing += 1
            division = self.divisions.of(slip.key()) or ""
            self.table.insert("", "end", iid=str(i),
                              values=(pages, who, division, source, name), tags=tags)
        text = f"{len(self.slips)} payslips"
        if replaced:
            text += f" — {replaced - extra} replaced by a correction (blue)"
            if extra:
                text += f", {extra} added (not in the main file)"
        if missing:
            text += f" — {missing} without a name (red): double-click to name them"
        self.status.config(text=text)

    def rename(self, event):
        row = self.table.identify_row(event.y)
        if not row:
            return
        i = int(row)
        new = simpledialog.askstring(
            TITLE, "File name:", initialvalue=self.names[i][:-4], parent=self)
        if new:
            new = splitter.clean_name(new)
            if new:
                self.names[i] = new + ".pdf"
                self.custom_names[self.slips[i].key()] = self.names[i]
                self.table.set(row, "file", self.names[i])

    def split(self):
        if not self.pdf:
            return
        lower = [n.lower() for n in self.names]
        if len(set(lower)) != len(lower):
            messagebox.showerror(TITLE, "Two payslips have the same file name. "
                                 "Double-click one of them to change it.")
            return
        folder = self.pdf.parent
        png, pdf = self.png_var.get(), self.pdf_var.get()
        if not (png or pdf):
            messagebox.showinfo(TITLE, "Tick PDF, PNG or both to choose what to save.")
            return
        targets = self._targets()
        files = splitter.output_names(self.slips, targets, png, pdf)
        existing = [n for n in files if (folder / n).exists()]
        if existing and not messagebox.askyesno(
                TITLE,
                f"{len(existing)} of these files are already in\n{folder}\n\n"
                "Replace them?"):
            return
        # The table's file names (which the user may have changed) win.
        try:
            written = splitter.split(self.pdf, self.slips, targets, png=png, pdf=pdf)
        except Exception as e:
            messagebox.showerror(TITLE, f"Splitting failed:\n{e}")
            return
        kinds = " + ".join(k for k, on in (("PDF", pdf), ("PNG", png)) if on)
        what = f"{len(self.slips)} payslips ({kinds}, {len(written)} files)"
        self.status.config(text=f"Done: {what} saved")
        used = sorted({t.split("/")[0] for t in targets if "/" in t},
                      key=lambda d: self.divisions.categories.index(d)
                      if d in self.divisions.categories else 999)
        loose = sum(1 for t in targets if "/" not in t)
        where = ""
        if used:
            where = "\n\nIn subfolders: " + ", ".join(used)
            if loose:
                where += f"\n{loose} without a division are in the main folder."
        messagebox.showinfo(TITLE, f"Saved {what} in\n{folder}{where}")

    def _targets(self) -> list[str]:
        """Each slip's output path relative to the PDF's folder: the
        division's subfolder (if any) + the file name."""
        out = []
        for slip, name in zip(self.slips, self.names):
            division = self.divisions.of(slip.key())
            out.append(f"{division}/{name}" if division else name)
        return out

    def open_folder(self):
        if self.pdf:
            os.startfile(self.pdf.parent)

    # ---- divisions tab ---------------------------------------------------
    def _build_div_tab(self, tab):
        body = ttk.Frame(tab, padding=10)
        body.pack(fill="both", expand=True)

        left = ttk.Frame(body)
        left.pack(side="left", fill="y", padx=(0, 12))
        ttk.Label(left, text="Divisions", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.div_list = tk.Listbox(left, width=26, height=14, exportselection=False,
                                   activestyle="none", font=("Segoe UI", 10))
        self.div_list.pack(fill="y", expand=True, pady=(4, 6))
        self.div_list.bind("<<ListboxSelect>>", lambda e: self.fill_div_table())
        self.div_list.bind("<Double-1>", lambda e: self.rename_division())
        for text, cmd in (("Add division…", self.add_division),
                          ("Rename…", self.rename_division),
                          ("Delete", self.delete_division)):
            ttk.Button(left, text=text, command=cmd).pack(fill="x", pady=1)
        updown = ttk.Frame(left)
        updown.pack(fill="x", pady=(1, 0))
        ttk.Button(updown, text="▲ Up", command=lambda: self.move_division(-1)
                   ).pack(side="left", fill="x", expand=True)
        ttk.Button(updown, text="▼ Down", command=lambda: self.move_division(1)
                   ).pack(side="left", fill="x", expand=True)

        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)
        self.div_title = ttk.Label(right, text="", font=("Segoe UI", 10, "bold"))
        self.div_title.pack(anchor="w")
        frame = ttk.Frame(right)
        frame.pack(fill="both", expand=True, pady=(4, 6))
        self.div_table = ttk.Treeview(frame, columns=("name", "id", "division"),
                                      show="headings", selectmode="extended")
        for cid, head, width, anchor in (("name", "Worker", 220, "e"),
                                         ("id", "ID", 100, "center"),
                                         ("division", "Division", 140, "center")):
            self.div_table.heading(cid, text=head)
            self.div_table.column(cid, width=width, anchor=anchor)
        self.div_table.tag_configure("none", background="#fff6cc")
        self.div_table.tag_configure("away", foreground="#a0a0a0")
        bar = ttk.Scrollbar(frame, orient="vertical", command=self.div_table.yview)
        self.div_table.configure(yscrollcommand=bar.set)
        self.div_table.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")

        move = ttk.Frame(right)
        move.pack(fill="x")
        ttk.Label(move, text="Put the selected workers in:").pack(side="left")
        self.div_target = ttk.Combobox(move, state="readonly", width=18)
        self.div_target.pack(side="left", padx=6)
        ttk.Button(move, text="Move", command=self.move_workers).pack(side="left")
        self.div_status = ttk.Label(move, text="", foreground="#555")
        self.div_status.pack(side="left", padx=12)
        ttk.Label(right, foreground="#777", text=(
            "Select several workers with Ctrl or Shift. When splitting, each "
            "division becomes a subfolder; workers without one stay in the main folder."
        )).pack(anchor="w", pady=(6, 0))
        ttk.Label(right, foreground="#777",
                  text=f"Divisions and extra pay are saved in {extras.data_dir()}"
                  ).pack(anchor="w")

    NO_DIVISION = "No division"
    ALL = "All workers"

    def _div_selected(self) -> str:
        sel = self.div_list.curselection()
        return self._div_entries[sel[0]] if sel else self.ALL

    def fill_divisions(self, select: str | None = None):
        """Refresh the division list (with counts) and the workers table."""
        current = select or (self._div_selected() if hasattr(self, "_div_entries")
                             else self.ALL)
        rows = self._div_workers()
        counts: dict[str, int] = {}
        for key, _, _ in rows:
            d = self.divisions.of(key) or self.NO_DIVISION
            counts[d] = counts.get(d, 0) + 1
        self._div_entries = [self.ALL, self.NO_DIVISION] + self.divisions.categories
        self.div_list.delete(0, "end")
        for entry in self._div_entries:
            n = len(rows) if entry == self.ALL else counts.get(entry, 0)
            self.div_list.insert("end", f"{entry}  ({n})")
        self.div_list.itemconfig(0, foreground="#333")
        self.div_list.itemconfig(1, foreground="#a07000")
        if current not in self._div_entries:
            current = self.ALL
        i = self._div_entries.index(current)
        self.div_list.selection_clear(0, "end")
        self.div_list.selection_set(i)
        self.div_list.see(i)
        self.div_target["values"] = self.divisions.categories + [self.NO_DIVISION]
        if self.div_target.get() not in self.div_target["values"]:
            self.div_target.set(self.divisions.categories[0]
                                if self.divisions.categories else self.NO_DIVISION)
        self.fill_div_table()
        if self.slips:   # the split tab shows each worker's division
            self.fill_table(getattr(self, "_extra_count", 0))

    def _div_workers(self) -> list[tuple[str, str, str]]:
        """(key, name, id): workers in the open payslips, then saved ones
        not in this month's file."""
        rows, seen = [], set()
        for s in self.slips:
            k = s.key()
            if k in seen or not s.found:
                continue
            seen.add(k)
            rows.append((k, f"{s.first} {s.last}".strip(), s.id_number))
        self._here = set(seen)
        for k, w in self.divisions.workers.items():
            if k not in seen:
                seen.add(k)
                rows.append((k, w.get("name", ""), k[3:] if k.startswith("id:") else ""))
        return rows

    def fill_div_table(self):
        chosen = self._div_selected()
        self.div_table.delete(*self.div_table.get_children())
        self.div_rows = []
        for key, name, idn in self._div_workers():
            d = self.divisions.of(key)
            if chosen == self.NO_DIVISION and d is not None:
                continue
            if chosen not in (self.ALL, self.NO_DIVISION) and d != chosen:
                continue
            tags = ("none",) if d is None else ()
            if key not in self._here:
                tags = ("away",)
            self.div_table.insert("", "end", iid=str(len(self.div_rows)), tags=tags,
                                  values=(name, idn, d or "—"))
            self.div_rows.append((key, name, idn))
        title = chosen if chosen != self.ALL else "All workers"
        if not self.slips:
            title += "  (open the payslips PDF to see this month's workers)"
        self.div_title.config(text=title)
        away = sum(1 for k, _, _ in self.div_rows if k not in self._here)
        self.div_status.config(text=f"{away} grey: not in this month's file" if away else "")

    def move_workers(self):
        picked = [self.div_rows[int(i)] for i in self.div_table.selection()]
        if not picked:
            messagebox.showinfo(TITLE, "Select one or more workers first.")
            return
        target = self.div_target.get()
        division = None if target == self.NO_DIVISION else target
        try:
            self.divisions.assign([(k, n) for k, n, _ in picked], division)
        except Exception as e:
            messagebox.showerror(TITLE, f"Could not save:\n{e}")
            return
        self.fill_divisions()

    def add_division(self):
        name = simpledialog.askstring(TITLE, "Name of the new division:", parent=self)
        if not name:
            return
        try:
            name = self.divisions.add(name)
        except Exception as e:
            messagebox.showerror(TITLE, str(e))
            return
        self.div_target.set(name)
        self.fill_divisions(select=name)

    def rename_division(self):
        old = self._div_selected()
        if old in (self.ALL, self.NO_DIVISION):
            return
        new = simpledialog.askstring(TITLE, f"New name for {old}:", initialvalue=old,
                                     parent=self)
        if not new or new == old:
            return
        try:
            new = self.divisions.rename(old, new)
        except Exception as e:
            messagebox.showerror(TITLE, str(e))
            return
        self.fill_divisions(select=new)

    def delete_division(self):
        name = self._div_selected()
        if name in (self.ALL, self.NO_DIVISION):
            return
        n = self.divisions.count(name)
        text = f"Delete the division {name}?"
        if n:
            text += f"\n\nIts {n} worker{'s' if n > 1 else ''} will have no division."
        if not messagebox.askyesno(TITLE, text):
            return
        self.divisions.remove(name)
        self.fill_divisions(select=self.ALL)

    def move_division(self, step: int):
        name = self._div_selected()
        if name in (self.ALL, self.NO_DIVISION):
            return
        self.divisions.move(name, step)
        self.fill_divisions(select=name)

    # ---- compare tab -----------------------------------------------------
    def _main_month(self) -> tuple[str, str]:
        months = [(s.month, s.year) for s in self.main_slips if s.month]
        return max(set(months), key=months.count) if months else ("", "")

    @staticmethod
    def _fmt_month(month: str, year: str) -> str:
        return f"{month}/{year}" if month else "an unknown month"

    def load_reports(self):
        paths = filedialog.askopenfilenames(
            title="Choose EZShift salary reports",
            initialdir=Path.home() / "Downloads",
            filetypes=[("Excel files", "*.xlsx")])
        problems = []
        month = self._main_month()
        for p in map(Path, paths):
            try:
                report = ezshift.read_report(p)
            except Exception as e:
                problems.append(f"{p.name}: {e}")
                continue
            dup = self.comparison.add(report)
            if dup:
                problems.append(f"{p.name}: same figures as {dup.name}, "
                                "already loaded - not added again")
                continue
            if month[0] and report.month and (report.month, report.year) != month:
                problems.append(f"{p.name}: is for "
                                f"{self._fmt_month(report.month, report.year)}, "
                                f"the payslips are for {self._fmt_month(*month)}")
        if paths:
            self.fill_compare()
        if problems:
            messagebox.showwarning(TITLE, "\n".join(problems))

    def clear_reports(self):
        self.comparison = ezshift.Comparison()
        self.fill_compare()

    def fill_compare(self):
        self.ctable.delete(*self.ctable.get_children())
        n = len(self.comparison.reports)
        self.rep_label.config(
            text=("No reports loaded" if not n else
                  f"{n} report{'s' if n > 1 else ''}: "
                  + ", ".join(p.name for p in self.comparison.reports)),
            foreground="#555" if not n else "black")
        self.clear_rep_btn.config(state="normal" if n else "disabled")
        if not self.slips and not n:
            return
        counts: dict[str, int] = {}
        self.lines = self.comparison.lines(self.slips, self.extras, self._month_key())
        for i, line in enumerate(self.lines):
            state = line.state
            counts[state] = counts.get(state, 0) + 1
            diff = "" if line.diff is None else \
                f"{line.diff:+,.2f}" if line.diff else "0.00"
            note = {"grey": "not in any loaded report",
                    "same": "same",
                    "rounding": "rounding (less than 1 shekel)",
                    "differs": "DIFFERENT",
                    "no_slip": "in the report, but no payslip",
                    "missing": "a figure is missing"}[state]
            if len(line.reports) > 1:
                note += f" — from {len(line.reports)} reports added up"
            self.ctable.insert("", "end", iid=str(i), tags=(state,), values=(
                line.name, line.id_number, money(line.net), money(line.gross),
                line.extra_text, diff, note))
        if not n:
            self.cstatus.config(text=f"{len(self.slips)} payslips. Load an EZShift "
                                "report to compare.")
            return
        checked = sum(v for k, v in counts.items() if k != "grey")
        parts = [f"{checked} checked"]
        for key, label in (("differs", "different (red)"),
                           ("rounding", "rounding (yellow)"),
                           ("same", "same (green)"),
                           ("no_slip", "without a payslip (orange)"),
                           ("missing", "missing a figure (orange)"),
                           ("grey", "not in any report (grey)")):
            if counts.get(key):
                parts.append(f"{counts[key]} {label}")
        self.cstatus.config(text=", ".join(parts)
                            + ". Double-click a worker to set extra pay.")

    def _month_key(self) -> str:
        """"YYYY-MM" of the payslips (else of the reports), for one-offs."""
        month, year = self._main_month()
        if not month and self.comparison.months():
            month, year = sorted(self.comparison.months())[-1]
        return f"{year}-{month}" if month else ""

    def edit_extra(self, event):
        row = self.ctable.identify_row(event.y)
        if not row:
            return
        line = self.lines[int(row)]
        current = self.extras.get(line.key) or extras.Extra()
        dialog = ExtraDialog(self, line.name, current, self._month_key())
        self.wait_window(dialog)
        if dialog.result is not None:
            dialog.result.name = line.name
            try:
                self.extras.set(line.key, dialog.result)
            except Exception as e:
                messagebox.showerror(TITLE, f"Could not save:\n{e}")
            self.fill_compare()


    # ---- daily hours (for EZShift's entry screen) --------------------------
    def _build_days_tab(self, tab):
        top = ttk.Frame(tab, padding=10)
        top.pack(fill="x")
        ttk.Label(top, text="Month:").pack(side="left")
        today = __import__("datetime").date.today()
        months = []
        y, m = today.year, today.month
        for _ in range(4):
            months.append(f"{m:02d}/{y}")
            y, m = (y, m - 1) if m > 1 else (y - 1, 12)
        self.days_month = tk.StringVar(value=months[0])
        box = ttk.Combobox(top, textvariable=self.days_month, values=months, width=9, state="readonly")
        box.pack(side="left", padx=(4, 8))
        box.bind("<<ComboboxSelected>>", lambda e: self.show_cached_month())
        self.days_load_btn = ttk.Button(top, text="Load from nile-manager", command=self.load_month)
        self.days_load_btn.pack(side="left")
        ttk.Button(top, text="Rates...", command=self.edit_rates).pack(side="left", padx=8)
        self.days_status = ttk.Label(top, text="", foreground="#555")
        self.days_status.pack(side="left", padx=8, fill="x", expand=True)

        body = ttk.Frame(tab, padding=(10, 0, 10, 0))
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body)
        left.pack(side="left", fill="y")
        ttk.Label(left, text="Days", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.days_listbox = tk.Listbox(left, width=24, exportselection=False, font=("Segoe UI", 10))
        self.days_listbox.pack(fill="y", expand=True, pady=(4, 0))
        self.days_listbox.bind("<<ListboxSelect>>", lambda e: self.fill_day())

        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True, padx=(10, 0))
        self.day_title = ttk.Label(right, text="", font=("Segoe UI", 12, "bold"))
        self.day_title.pack(anchor="w")
        self.day_tips = ttk.Label(right, text="", font=("Segoe UI", 11))
        self.day_tips.pack(anchor="w", pady=(2, 6))
        frame = ttk.Frame(right)
        frame.pack(fill="both", expand=True)
        cols = [("start", "Start", 70), ("end", "End", 70), ("hours", "Hours", 70),
                ("hourly", "Per hour", 90), ("total", "Total", 90), ("note", "Note", 300)]
        self.day_table = ttk.Treeview(frame, columns=[c[0] for c in cols], show="tree headings")
        self.day_table.heading("#0", text="Worker")
        self.day_table.column("#0", width=200, anchor="e")
        for cid, head, width in cols:
            self.day_table.heading(cid, text=head)
            self.day_table.column(cid, width=width, anchor="w" if cid == "note" else "center",
                                  stretch=cid == "note")
        bar = ttk.Scrollbar(frame, orient="vertical", command=self.day_table.yview)
        self.day_table.configure(yscrollcommand=bar.set)
        self.day_table.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        self.day_table.tag_configure("group", background="#e8e8f4", font=("Segoe UI", 10, "bold"))
        self.day_table.tag_configure("cut", background="#fff6d5")
        self.day_table.tag_configure("bad", background="#ffd9d9")
        self.day_table.bind("<Double-1>", self.change_group)
        ttk.Label(tab, padding=(10, 4, 10, 8), foreground="#666", wraplength=1040, justify="left", text=(
            "Day shifts (before 15:00) are Hummus on Fri/Sat and Hauling Sun-Thu; evening shifts are Ladin for "
            "Ladin workers (not Fri), otherwise the bar's. Yellow: hours cut to the group's window. Red: check by hand. "
            "The bar's per hour is the one nile-manager logged for the day, when it has. "
            "Double-click a worker to move the shift to another group.")).pack(fill="x")
        self.show_cached_month()

    def _days_ym(self) -> tuple[int, int]:
        m, y = self.days_month.get().split("/")
        return int(y), int(m)

    def show_cached_month(self):
        y, m = self._days_ym()
        data = nile_manager.cached(y, m)
        self.month_data = data
        self.days_status.config(text="Saved copy; press Load for the newest." if data else
                                "Press Load to read this month's hours from nile-manager.")
        self.fill_days()

    def load_month(self):
        import threading
        y, m = self._days_ym()
        self.days_load_btn.state(["disabled"])
        self.days_status.config(text="Reading from nile-manager (up to 2 minutes if it was asleep)...")

        def work():
            try:
                data, error = nile_manager.fetch_month(y, m), None
            except nile_manager.NotConnected as e:
                data, error = None, str(e)
            except Exception as e:   # no internet, site down, timeout
                data, error = None, f"Could not reach nile-manager: {e}"
            self.after(0, lambda: self._month_loaded(y, m, data, error))
        threading.Thread(target=work, daemon=True).start()

    def _month_loaded(self, y, m, data, error):
        self.days_load_btn.state(["!disabled"])
        if error:
            self.days_status.config(text=error)
            return
        if (y, m) != self._days_ym():
            return
        self.month_data = data
        stamp = __import__("datetime").datetime.now().strftime("%H:%M")
        self.days_status.config(text=f"Read at {stamp}.")
        self.fill_days()

    def _ladin(self) -> days.LadinWorkers:
        names = [w["name"] for w in self.divisions.workers.values() if w.get("division") == "לדין"]
        return days.LadinWorkers.from_sources((self.month_data or {}).get("ignored", []), names)

    def fill_days(self, keep: str | None = None):
        self.days_listbox.delete(0, "end")
        self.day_list = []
        if self.month_data:
            y, m = self._days_ym()
            built = days.build(self.month_data, self._ladin(), self.day_settings.overrides)
            self.day_list = [d for d in built if (d.day.year, d.day.month) == (y, m)]
        for d in self.day_list:
            tips = f"{d.tips:,.0f}" if d.has_z else "no Z"
            self.days_listbox.insert("end", f"{d.day:%a %d/%m}   tips {tips}")
        if self.day_list:
            index = next((i for i, d in enumerate(self.day_list) if d.day.isoformat() == keep), len(self.day_list) - 1)
            self.days_listbox.selection_set(index)
            self.days_listbox.see(index)
        self.fill_day()

    def fill_day(self):
        t = self.day_table
        t.delete(*t.get_children())
        self.day_rows = {}
        sel = self.days_listbox.curselection()
        if not sel:
            self.day_title.config(text="")
            self.day_tips.config(text="")
            return
        d = self.day_list[sel[0]]
        rates = self.day_settings.rates
        self.day_title.config(text=f"{d.day:%A %d/%m/%Y}")
        if d.has_z:
            self.day_tips.config(text=f"Tips: {d.tips:,.2f}   (cash {d.cash_tip or 0:,.2f} + card {d.credit_tip or 0:,.2f})")
        else:
            self.day_tips.config(text="Tips: no Z report for this day")
        for group in days.GROUPS:
            shifts = d.of(group)
            if not shifts:
                continue
            hourly = d.hourly(group, rates)
            per = f"{hourly:,.2f}" if hourly is not None else "-"
            head = t.insert("", "end", text=f"{days.LABELS[group]}  ({len(shifts)})", open=True, tags=("group",),
                            values=("", "", f"{d.hours(group):g}", per, "", ""))
            for s in shifts:
                total = f"{s.hours * hourly:,.2f}" if hourly is not None and s.hours else ""
                tag = "bad" if not s.hours or not s.clocked or "nile-manager has" in s.note else ("cut" if s.note else "")
                iid = t.insert(head, "end", text=s.name, tags=(tag,), values=(
                    f"{s.start_at:%H:%M}" if s.start_at else "",
                    f"{s.end_at:%H:%M}" if s.end_at else "",
                    f"{s.hours:g}", per, total, s.note))
                self.day_rows[iid] = s

    def change_group(self, event):
        iid = self.day_table.identify_row(event.y)
        shift = self.day_rows.get(iid)
        if shift is None:
            return
        dlg = GroupDialog(self, shift)
        self.wait_window(dlg)
        if dlg.result is None:
            return
        if dlg.result == shift.auto_group:
            self.day_settings.overrides.pop(shift.key, None)
        else:
            self.day_settings.overrides[shift.key] = dlg.result
        self._save_day_settings()
        self.fill_days(keep=shift.day.isoformat())

    def edit_rates(self):
        dlg = RatesDialog(self, self.day_settings.rates)
        self.wait_window(dlg)
        if dlg.result:
            self.day_settings.rates.update(dlg.result)
            self._save_day_settings()
            sel = self.days_listbox.curselection()
            self.fill_days(keep=self.day_list[sel[0]].day.isoformat() if sel else None)

    def _save_day_settings(self):
        try:
            self.day_settings.save()
        except OSError as e:
            messagebox.showerror(TITLE, f"Could not save:\n{e}")


def _center(dialog, parent):
    dialog.update_idletasks()
    x = parent.winfo_rootx() + (parent.winfo_width() - dialog.winfo_reqwidth()) // 2
    y = parent.winfo_rooty() + (parent.winfo_height() - dialog.winfo_reqheight()) // 3
    dialog.geometry(f"+{max(x, 0)}+{max(y, 0)}")
    dialog.grab_set()


class GroupDialog(tk.Toplevel):
    """Moves one shift to another group."""

    def __init__(self, parent, shift: days.Shift):
        super().__init__(parent)
        self.title("Shift group")
        self.transient(parent)
        self.resizable(False, False)
        self.result: str | None = None
        f = ttk.Frame(self, padding=14)
        f.pack(fill="both")
        clocked = f"{shift.start:%d/%m %H:%M} - {shift.end:%H:%M}" if shift.end else f"{shift.start:%d/%m %H:%M}"
        ttk.Label(f, text=shift.name, font=("Segoe UI", 11, "bold")).pack(anchor="e")
        ttk.Label(f, text=f"Clocked {clocked}").pack(anchor="w", pady=(4, 8))
        self.choice = tk.StringVar(value=shift.group)
        for g in days.GROUPS:
            label = days.LABELS[g] + ("  (by the clock)" if g == shift.auto_group else "")
            ttk.Radiobutton(f, text=label, value=g, variable=self.choice).pack(anchor="w")
        buttons = ttk.Frame(f)
        buttons.pack(anchor="e", pady=(12, 0))
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="Save", command=self.save).pack(side="right", padx=6)
        self.bind("<Return>", lambda e: self.save())
        self.bind("<Escape>", lambda e: self.destroy())
        _center(self, parent)

    def save(self):
        self.result = self.choice.get()
        self.destroy()


class RatesDialog(tk.Toplevel):
    """The hourly rate of each group (the bar's is its base; tips are added)."""

    def __init__(self, parent, rates: dict):
        super().__init__(parent)
        self.title("Hourly rates")
        self.transient(parent)
        self.resizable(False, False)
        self.result: dict | None = None
        f = ttk.Frame(self, padding=14)
        f.pack(fill="both")
        self.vars = {}
        for r, g in enumerate(days.GROUPS):
            label = days.LABELS[g] + (" base (+ tips)" if g == "bar" else "")
            ttk.Label(f, text=label + ":").grid(row=r, column=0, sticky="w", pady=3)
            var = tk.StringVar(value=f"{rates[g]:g}")
            ttk.Entry(f, textvariable=var, width=10).grid(row=r, column=1, sticky="w", padx=(8, 0))
            self.vars[g] = var
        buttons = ttk.Frame(f)
        buttons.grid(row=len(days.GROUPS), column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="Save", command=self.save).pack(side="right", padx=6)
        self.bind("<Return>", lambda e: self.save())
        self.bind("<Escape>", lambda e: self.destroy())
        _center(self, parent)

    def save(self):
        result = {}
        for g, var in self.vars.items():
            value = splitter.to_number(var.get().strip())
            if value is None or value < 0:
                messagebox.showerror(TITLE, f"{days.LABELS[g]}: '{var.get()}' is not a number", parent=self)
                return
            result[g] = float(value)
        self.result = result
        self.destroy()


class ExtraDialog(tk.Toplevel):
    """Bonus / complete-to / this month's one-off for one worker."""

    def __init__(self, parent, name: str, current: extras.Extra, month: str):
        super().__init__(parent)
        self.title(f"Extra pay - {name}")
        self.transient(parent)
        self.resizable(False, False)
        self.result: extras.Extra | None = None
        self.current, self.month = current, month
        once = current.one_offs(month)

        f = ttk.Frame(self, padding=14)
        f.pack(fill="both")
        ttk.Label(f, text=name, font=("Segoe UI", 11, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="e", pady=(0, 10))

        def field(r, label, value, hint):
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=3)
            var = tk.StringVar(value=value)
            ttk.Entry(f, textvariable=var, width=16).grid(row=r, column=1, sticky="w")
            ttk.Label(f, text=hint, foreground="#777").grid(
                row=r + 1, column=0, columnspan=2, sticky="w", pady=(0, 6))
            return var

        def num(v):
            return "" if not v else f"{v:g}"

        self.bonus = field(1, "Bonus every month:", num(current.bonus),
                           "Added to EZShift's gross every month, e.g. 300.")
        self.complete = field(3, "Complete salary to:", num(current.complete_to),
                              "If the pay is lower, it is topped up to this, e.g. 15000.")
        shown = f"{month[5:]}/{month[:4]}" if month else "this month"
        self.once_amount = field(5, f"Only in {shown}:",
                                 num(sum(o.amount for o in once)),
                                 "Money for this month only, e.g. pay missed last month.")
        ttk.Label(f, text="Note for it:").grid(row=7, column=0, sticky="w")
        self.once_note = tk.StringVar(value="; ".join(o.note for o in once if o.note))
        ttk.Entry(f, textvariable=self.once_note, width=30).grid(row=7, column=1, sticky="w")

        buttons = ttk.Frame(f)
        buttons.grid(row=8, column=0, columnspan=2, sticky="e", pady=(14, 0))
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="Save", command=self.save).pack(side="right", padx=6)
        self.bind("<Return>", lambda e: self.save())
        self.bind("<Escape>", lambda e: self.destroy())
        # open in the middle of the main window
        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_reqwidth()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        self.grab_set()

    def save(self):
        def number(var, label):
            text = var.get().strip()
            if not text:
                return None
            value = splitter.to_number(text)
            if value is None:
                raise ValueError(f"{label}: '{text}' is not a number")
            return value
        try:
            bonus = number(self.bonus, "Bonus") or 0.0
            complete = number(self.complete, "Complete salary to")
            once = number(self.once_amount, "This month")
        except ValueError as e:
            messagebox.showerror(TITLE, str(e), parent=self)
            return
        result = extras.Extra(bonus=bonus, complete_to=complete,
                              once=dict(self.current.once))
        if self.month:
            if once:
                result.once[self.month] = [extras.OneOff(once, self.once_note.get().strip())]
            else:
                result.once.pop(self.month, None)
        self.result = result
        self.destroy()


def main():
    # Own taskbar identity: Windows then shows this window's icon instead of
    # a cached copy of the exe's icon, and doesn't group it with other apps.
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Nile.Salary")
    except Exception:
        pass
    start = sys.argv[1] if len(sys.argv) > 1 else None
    App(start).mainloop()


if __name__ == "__main__":
    main()
