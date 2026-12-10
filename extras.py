"""Pay on the slip that EZShift doesn't know about, per worker, so the
comparison expects it instead of flagging it:

- bonus:        a set amount every month (e.g. +300).
- complete_to:  the salary is topped up to this amount (e.g. 15,000) when
                EZShift's gross is lower.
- one-offs:     money for one month only, with a note (e.g. pay that was
                missed last month). Kept per month "YYYY-MM".

Expected net = max(EZShift gross + bonus, complete_to) + this month's
one-offs.

Saved as JSON in Documents\\Nile Salary\\workers.json (or the folder in the
NILE_SALARY_DATA environment variable, used by the tests), keyed by the
worker's ID number like everything else.
"""
from __future__ import annotations

import json
import os
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path


def _documents() -> Path:
    """The user's Documents folder, also when Windows has moved it (e.g. to
    OneDrive)."""
    try:
        import ctypes
        from ctypes import wintypes
        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        # CSIDL_PERSONAL = 5 (Documents)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:
            return Path(buf.value)
    except Exception:
        pass
    return Path.home() / "Documents"


def data_dir() -> Path:
    """Where bonuses and divisions are kept: Documents\\Nile Salary.

    Not AppData: programs started from inside some apps (e.g. the Claude
    desktop app) get a private copy of AppData, so settings saved there
    were invisible when the program was opened from the Desktop."""
    override = os.environ.get("NILE_SALARY_DATA")
    if override:
        return Path(override)
    return _documents() / "Nile Salary"


def legacy_dir() -> Path:
    """Where versions up to 0.5.0 saved (AppData\\Roaming\\Nile Salary)."""
    return Path(os.environ.get("APPDATA", Path.home())) / "Nile Salary"


def data_file(name: str) -> Path:
    """Path of a settings file; copied over from the old AppData folder the
    first time, so nothing saved by an older version is lost."""
    path = data_dir() / name
    if not path.exists() and not os.environ.get("NILE_SALARY_DATA"):
        old = legacy_dir() / name
        if old.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(old, path)
    return path


@dataclass
class OneOff:
    amount: float
    note: str = ""


@dataclass
class Extra:
    name: str = ""                       # for reading the file by hand
    bonus: float = 0.0
    complete_to: float | None = None
    once: dict[str, list[OneOff]] = field(default_factory=dict)  # "YYYY-MM"

    def one_offs(self, month: str) -> list[OneOff]:
        return self.once.get(month, [])

    def expected(self, gross: float, month: str) -> float:
        value = gross + self.bonus
        if self.complete_to is not None:
            value = max(value, self.complete_to)
        return value + sum(o.amount for o in self.one_offs(month))

    def describe(self, month: str) -> str:
        """Short text for the table, e.g. '+300 bonus, +513.07 back pay'."""
        parts = []
        if self.bonus:
            parts.append(f"{self.bonus:+,.2f} bonus".replace(".00 ", " "))
        if self.complete_to is not None:
            parts.append(f"to {self.complete_to:,.2f}".replace(".00", ""))
        for o in self.one_offs(month):
            text = f"{o.amount:+,.2f}".replace(".00", "")
            parts.append(f"{text} {o.note}".strip() if o.note else text)
        return ", ".join(parts)

    def empty(self) -> bool:
        return not self.bonus and self.complete_to is None and \
            not any(self.once.values())


class Extras:
    def __init__(self, path: Path | None = None):
        self.path = path or data_file("workers.json")
        self.by_key: dict[str, Extra] = {}
        self.load()

    def load(self):
        self.by_key = {}
        if not self.path.exists():
            return
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        for key, e in raw.items():
            self.by_key[key] = Extra(
                name=e.get("name", ""), bonus=float(e.get("bonus", 0) or 0),
                complete_to=e.get("complete_to"),
                once={m: [OneOff(float(o["amount"]), o.get("note", ""))
                          for o in items]
                      for m, items in e.get("once", {}).items() if items})

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {k: asdict(e) for k, e in self.by_key.items() if not e.empty()}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        tmp.replace(self.path)

    def get(self, key: str) -> Extra | None:
        return self.by_key.get(key)

    def set(self, key: str, extra: Extra):
        if extra.empty():
            self.by_key.pop(key, None)
        else:
            self.by_key[key] = extra
        self.save()
