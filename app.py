"""Nile Salary: split the accountant's combined payslip PDF into one file
per worker, saved next to the original and named YYYY_MM_First_Last.pdf.

Open a PDF with the button, or drop the PDF onto the program's icon.
"""
from __future__ import annotations

import os
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import splitter

VERSION = "0.2.0"


class App(tk.Tk):
    def __init__(self, start_file: str | None = None):
        super().__init__()
        self.title(f"Nile Salary {VERSION}")
        self.geometry("760x620")
        self.minsize(560, 400)
        self.pdf: Path | None = None
        self.slips: list[splitter.Slip] = []
        self.names: list[str] = []

        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")
        ttk.Button(top, text="Open payslips PDF…", command=self.choose).pack(side="left")
        self.file_label = ttk.Label(top, text="No file chosen yet", foreground="#555")
        self.file_label.pack(side="left", padx=10)

        mid = ttk.Frame(self, padding=(10, 0))
        mid.pack(fill="both", expand=True)
        cols = ("pages", "name", "file")
        self.table = ttk.Treeview(mid, columns=cols, show="headings")
        self.table.heading("pages", text="Page")
        self.table.heading("name", text="Worker")
        self.table.heading("file", text="File name (double-click to change)")
        self.table.column("pages", width=60, anchor="center", stretch=False)
        self.table.column("name", width=220, anchor="e")
        self.table.column("file", width=420, anchor="w")
        self.table.tag_configure("missing", background="#ffe0e0")
        bar = ttk.Scrollbar(mid, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=bar.set)
        self.table.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        self.table.bind("<Double-1>", self.rename)

        bottom = ttk.Frame(self, padding=10)
        bottom.pack(fill="x")
        self.open_btn = ttk.Button(bottom, text="Open folder", command=self.open_folder,
                                   state="disabled")
        self.open_btn.pack(side="right")
        self.split_btn = ttk.Button(bottom, text="Split into files", command=self.split,
                                    state="disabled")
        self.split_btn.pack(side="right", padx=8)
        self.png_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(bottom, text="Also save as PNG", variable=self.png_var
                        ).pack(side="right")
        # Packed last so a long message never squeezes the buttons.
        self.status = ttk.Label(bottom, text="")
        self.status.pack(side="left", fill="x", expand=True)

        if start_file:
            self.after(100, lambda: self.load(Path(start_file)))

    # ---- actions -------------------------------------------------------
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
            messagebox.showerror("Nile Salary", f"Could not read this file:\n{e}")
            return
        self.pdf, self.slips = path, slips
        self.names = splitter.plan_names(slips)
        self.file_label.config(text=str(path), foreground="black")
        self.fill_table()
        self.split_btn.config(state="normal" if slips else "disabled")
        self.open_btn.config(state="normal")

    def fill_table(self):
        self.table.delete(*self.table.get_children())
        missing = 0
        for i, (slip, name) in enumerate(zip(self.slips, self.names)):
            pages = ", ".join(str(p + 1) for p in slip.pages)
            who = f"{slip.first} {slip.last}".strip() or "name not found"
            tags = () if slip.found else ("missing",)
            missing += not slip.found
            self.table.insert("", "end", iid=str(i), values=(pages, who, name), tags=tags)
        text = f"{len(self.slips)} payslips found"
        if missing:
            text += f" — {missing} without a name (red): double-click to name them"
        self.status.config(text=text)

    def rename(self, event):
        row = self.table.identify_row(event.y)
        if not row:
            return
        i = int(row)
        new = simpledialog.askstring(
            "Nile Salary", "File name:", initialvalue=self.names[i][:-4], parent=self)
        if new:
            new = splitter.clean_name(new)
            if new:
                self.names[i] = new + ".pdf"
                self.table.set(row, "file", self.names[i])

    def split(self):
        if not self.pdf:
            return
        lower = [n.lower() for n in self.names]
        if len(set(lower)) != len(lower):
            messagebox.showerror("Nile Salary", "Two payslips have the same file name. "
                                 "Double-click one of them to change it.")
            return
        folder = self.pdf.parent
        png = self.png_var.get()
        files = splitter.output_names(self.slips, self.names, png)
        existing = [n for n in files if (folder / n).exists()]
        if existing and not messagebox.askyesno(
                "Nile Salary",
                f"{len(existing)} of these files are already in\n{folder}\n\n"
                "Replace them?"):
            return
        # The table's file names (which the user may have changed) win.
        try:
            written = splitter.split(self.pdf, self.slips, self.names, png=png)
        except Exception as e:
            messagebox.showerror("Nile Salary", f"Splitting failed:\n{e}")
            return
        what = f"{len(self.slips)} payslips"
        if png:
            what += f" (PDF + PNG, {len(written)} files)"
        self.status.config(text=f"Done: {what} saved")
        messagebox.showinfo("Nile Salary", f"Saved {what} in\n{folder}")

    def open_folder(self):
        if self.pdf:
            os.startfile(self.pdf.parent)


def main():
    start = sys.argv[1] if len(sys.argv) > 1 else None
    App(start).mainloop()


if __name__ == "__main__":
    main()
