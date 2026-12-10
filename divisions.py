"""Divisions: named categories (e.g. שחורי, אוגנדה, חומוס, הנהלה) that
workers are sorted into. When splitting, each worker's files go into a
subfolder named after their division; workers without a division stay in
the main folder.

Saved as JSON in Documents\\Nile Salary next to the extra pay (see extras.data_dir), keyed by the
worker's ID number like everything else:
    {"categories": ["שחורי", ...],
     "workers": {"id:123": {"name": "דנה כהן", "division": "שחורי"}}}
"""
from __future__ import annotations

import json
from pathlib import Path

from extras import data_file
from splitter import clean_name

DEFAULT_CATEGORIES = ["שחורי", "אוגנדה", "חומוס", "הנהלה"]


class Divisions:
    def __init__(self, path: Path | None = None):
        self.path = path or data_file("divisions.json")
        self.categories: list[str] = []
        self.workers: dict[str, dict] = {}   # key -> {"name", "division"}
        self.load()

    # ---- file ------------------------------------------------------------
    def load(self):
        if not self.path.exists():
            self.categories = list(DEFAULT_CATEGORIES)
            self.workers = {}
            return
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.categories = [c for c in raw.get("categories", []) if c]
        self.workers = {k: dict(v) for k, v in raw.get("workers", {}).items()
                        if v.get("division") in self.categories}

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"categories": self.categories, "workers": self.workers}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        tmp.replace(self.path)

    # ---- categories ------------------------------------------------------
    @staticmethod
    def clean(name: str) -> str:
        """A category name that is also a valid folder name."""
        return clean_name(name or "")

    def add(self, name: str) -> str:
        name = self.clean(name)
        if not name:
            raise ValueError("The name is empty.")
        if name.lower() in (c.lower() for c in self.categories):
            raise ValueError(f"There is already a division called {name}.")
        self.categories.append(name)
        self.save()
        return name

    def rename(self, old: str, new: str) -> str:
        new = self.clean(new)
        if not new:
            raise ValueError("The name is empty.")
        if new != old and new.lower() in (c.lower() for c in self.categories):
            raise ValueError(f"There is already a division called {new}.")
        self.categories[self.categories.index(old)] = new
        for w in self.workers.values():
            if w["division"] == old:
                w["division"] = new
        self.save()
        return new

    def remove(self, name: str):
        """Delete a division; its workers are left without one."""
        self.categories.remove(name)
        self.workers = {k: w for k, w in self.workers.items()
                        if w["division"] != name}
        self.save()

    def move(self, name: str, step: int):
        i = self.categories.index(name)
        j = max(0, min(len(self.categories) - 1, i + step))
        self.categories.insert(j, self.categories.pop(i))
        self.save()

    # ---- workers ---------------------------------------------------------
    def assign(self, items: list[tuple[str, str]], division: str | None):
        """items: (worker key, name). division None = no division."""
        for key, name in items:
            if division is None:
                self.workers.pop(key, None)
            else:
                if division not in self.categories:
                    raise ValueError(f"No division called {division}.")
                self.workers[key] = {"name": name, "division": division}
        self.save()

    def of(self, key: str) -> str | None:
        w = self.workers.get(key)
        return w["division"] if w else None

    def count(self, division: str) -> int:
        return sum(1 for w in self.workers.values() if w["division"] == division)
