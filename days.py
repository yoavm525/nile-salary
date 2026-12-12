"""The daily entry for EZShift's "ניהול שעות כניסה ויציאה" screen.

For each day: the tips (cash + card, one number) and every shift worked, split
into Uganda (the bar), Ladin, Hummus and Hauling, with its start and end hour
and the hourly wage.

Which group a shift is in is decided by when it was worked, not only by who
worked it:
  - a day shift is Hummus on Friday and Saturday and Hauling Sunday to
    Thursday. A day shift starts before DAYTIME_BEFORE, or starts before
    EVENING_FROM and ends inside the Hummus / Hauling hours (a short
    afternoon job is not a bar shift);
  - an evening shift is Ladin when the worker is a Ladin worker and it isn't
    Friday, otherwise it is the bar's.
Each group's hours are cut to its window (Hummus 06:00-18:00, Hauling
08:00-19:00, Ladin 17:00-03:00); the bar's are left as clocked. The bar's
hourly wage is its base plus the day's tips divided by the bar's hours; the
other groups get their set rate.

When nile-manager has the day logged (its "saved" hours, which may have been
fixed by hand), the bar's hourly wage is the one it logged, and a bar worker
whose logged hours differ from the clock, or who was logged with no clock
times at all, is pointed out.

The clock times come from nile-manager (see nile_manager.py), which reads
Beecomm's hours reports.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

GROUPS = ["bar", "ladin", "hummus", "hauling"]
LABELS = {"bar": "Uganda (bar)", "ladin": "Ladin", "hummus": "Hummus", "hauling": "Hauling"}
DEFAULT_RATES = {"bar": 50.0, "ladin": 60.0, "hummus": 70.0, "hauling": 60.0}

DAY_STARTS_AT = 5         # a clock-in before 05:00 belongs to the day before
DAYTIME_BEFORE = 15       # a shift starting before 15:00 is a day shift: Hummus or Hauling
EVENING_FROM = 17         # ...and so is one starting before 17:00 that ends inside the day hours
END_SLACK = timedelta(minutes=30)
MIN_SECONDS = 30 * 60     # shorter evening clock-ins are mistakes (nile-manager leaves them out too)
DAY_MIN_SECONDS = 10 * 60 # a hauling or hummus job can be short; under 10 minutes is still a mistake

FRIDAY, SATURDAY = 4, 5   # date.weekday()


def work_day(start: datetime) -> date:
    return (start - timedelta(hours=DAY_STARTS_AT)).date()


def window(group: str, day: date) -> tuple[datetime, datetime] | None:
    """Earliest start and latest end a group's shift is counted for, or None (the bar)."""
    at = lambda d, h: datetime(d.year, d.month, d.day, h)  # noqa: E731
    if group == "hummus":
        return at(day, 6), at(day, 18)
    if group == "hauling":
        return at(day, 8), at(day, 19)
    if group == "ladin":
        return at(day, 17), at(day + timedelta(days=1), 3)
    return None


def group_of(start: datetime, day: date, is_ladin: bool, end: datetime | None = None) -> str:
    day_group = "hummus" if day.weekday() in (FRIDAY, SATURDAY) else "hauling"
    if start.date() == day:
        if start.hour < DAYTIME_BEFORE:
            return day_group
        if start.hour < EVENING_FROM and end is not None and end <= window(day_group, day)[1] + END_SLACK:
            return day_group
    if is_ladin and day.weekday() != FRIDAY:
        return "ladin"
    return "bar"


def norm(name: str) -> str:
    for quote in ("`", "’", "׳", '"', "״"):
        name = name.replace(quote, "'")
    return " ".join(name.split()).casefold()


class LadinWorkers:
    """Who works at the Ladin: nile-manager's ignored staff marked Ladin, and the
    workers in Nile Salary's לדין division. A name matches the whole name or,
    for an entry that is only a first name, the first name."""

    def __init__(self, names: list[str]):
        self.full = {norm(n) for n in names if n.strip()}

    @classmethod
    def from_sources(cls, ignored: list[dict], division_names: list[str]) -> "LadinWorkers":
        marked = [e["name"] for e in ignored if "ladin" in norm(e.get("note", "")) or "לדין" in e.get("note", "")]
        return cls(marked + list(division_names))

    def __contains__(self, name: str) -> bool:
        n = norm(name)
        if n in self.full:
            return True
        if not n:
            return False
        first, alone = n.split(" ")[0], " " not in n
        # a one-word entry is a first name; a one-word report name is a first name too
        return any((" " not in e and e == first) or (alone and e.split(" ")[0] == n) for e in self.full)


@dataclass
class Shift:
    name: str                        # as the hours report prints it
    start: datetime                  # as clocked
    end: datetime | None
    day: date
    group: str
    auto_group: str
    start_at: datetime | None = None # as counted (cut to the group's window)
    end_at: datetime | None = None
    hours: float = 0.0
    note: str = ""
    roster: str | None = None        # nile-manager's name for the worker, when it knows it
    clocked: bool = True             # False: logged in nile-manager without clock times

    @property
    def key(self) -> str:
        """Names this shift in the saved group changes."""
        return f"{self.name}|{self.start.isoformat(timespec='minutes')}"


@dataclass
class Day:
    day: date
    cash_tip: float | None = None
    credit_tip: float | None = None
    shifts: list[Shift] = field(default_factory=list)
    has_z: bool = False
    saved: dict = field(default_factory=dict)    # roster name -> (hours, hourly wage) logged in nile-manager

    @property
    def tips(self) -> float:
        return (self.cash_tip or 0) + (self.credit_tip or 0)

    def of(self, group: str) -> list[Shift]:
        return sorted((s for s in self.shifts if s.group == group), key=lambda s: (s.start, s.name))

    def hours(self, group: str) -> float:
        return round(sum(s.hours for s in self.of(group)), 2)

    def hourly(self, group: str, rates: dict) -> float | None:
        base = float(rates.get(group, DEFAULT_RATES[group]))
        if group != "bar":
            return base
        if self.saved and base == DEFAULT_RATES["bar"]:      # what was paid, unless the base was changed here
            return round(max(w for _, w in self.saved.values()), 2)
        hours = self.hours("bar")
        if not hours:
            return None
        return round(base + self.tips / hours, 2)


def count(shift: Shift) -> None:
    """Fills start_at, end_at, hours and note from the group's window."""
    shift.note = ""
    if not shift.clocked:
        shift.note = "logged in nile-manager with no clock times: type its hours in EZShift by hand"
        return
    if shift.end is None:
        shift.start_at, shift.end_at, shift.hours = shift.start, None, 0.0
        shift.note = "no clock-out"
        return
    start, end = shift.start, shift.end
    limits = window(shift.group, shift.day)
    if limits:
        start, end = max(start, limits[0]), min(end, limits[1])
    shift.start_at, shift.end_at = start, end
    if end <= start:
        shift.hours = 0.0
        shift.note = f"clocked {shift.start:%H:%M}-{shift.end:%H:%M}, outside the {LABELS[shift.group]} hours"
        return
    shift.hours = round((end - start).total_seconds() / 3600, 2)
    if (start, end) != (shift.start, shift.end):
        shift.note = f"clocked {shift.start:%H:%M}-{shift.end:%H:%M}"
    if shift.group != shift.auto_group:
        shift.note = (shift.note + "; " if shift.note else "") + "group changed by hand"


def build(data: dict, ladin: LadinWorkers, overrides: dict | None = None) -> list[Day]:
    """Days (newest last) from nile-manager's month-shifts answer. `overrides`
    maps Shift.key to a group chosen by hand."""
    overrides = overrides or {}
    days: dict[date, Day] = {}
    seen = set()
    for z in data.get("days", []):
        day = date.fromisoformat(z["date"])
        d = days.setdefault(day, Day(day))
        d.cash_tip, d.credit_tip, d.has_z = z.get("cash_tip"), z.get("credit_tip"), True
        for raw in z.get("shifts", []):
            start = datetime.fromisoformat(raw["start"])
            name = raw["source_name"]
            if (name, start) in seen:                  # the same shift in two reports
                continue
            end = datetime.fromisoformat(raw["end"]) if raw.get("end") else None
            wd = work_day(start)
            auto = group_of(start, wd, name in ladin, end)
            shortest = DAY_MIN_SECONDS if auto in ("hummus", "hauling") else MIN_SECONDS
            if end is not None and raw.get("seconds", 0) < shortest:
                continue
            seen.add((name, start))
            s = Shift(name, start, end, wd, auto, auto, roster=raw.get("name"))
            s.group = overrides.get(s.key, auto)
            count(s)
            days.setdefault(wd, Day(wd)).shifts.append(s)
    for date_str, rows in data.get("saved", {}).items():
        day = date.fromisoformat(date_str)
        d = days.setdefault(day, Day(day))
        d.saved = {r["name"]: (float(r["hours"]), float(r["hourly_wage"])) for r in rows}
        compare_saved(d)
    return [days[k] for k in sorted(days)]


def compare_saved(d: Day) -> None:
    """Points out bar workers whose logged hours differ from the clock, and adds
    the ones logged with no clock times."""
    bar = d.of("bar")
    for name, (hours, _) in d.saved.items():
        mine = [s for s in bar if s.roster == name]
        if not mine:
            s = Shift(name, datetime(d.day.year, d.day.month, d.day.day, 23, 59), None, d.day, "bar", "bar",
                      hours=round(hours, 2), roster=name, clocked=False)
            count(s)
            s.hours = round(hours, 2)
            d.shifts.append(s)
            continue
        clock = sum(s.hours for s in mine)
        if abs(clock - hours) > 0.05:
            mine[0].note = (mine[0].note + "; " if mine[0].note else "") + \
                f"nile-manager has {hours:g} h (fixed by hand?)"


class Settings:
    """The rates and the groups changed by hand, kept in the data folder."""

    def __init__(self, path=None):
        from extras import data_file
        self.path = path or data_file("days.json")
        self.rates = dict(DEFAULT_RATES)
        self.overrides: dict[str, str] = {}
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            self.rates.update({k: float(v) for k, v in saved.get("rates", {}).items() if k in DEFAULT_RATES})
            self.overrides = {k: v for k, v in saved.get("overrides", {}).items() if v in GROUPS}
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"rates": self.rates, "overrides": self.overrides},
                                  ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)
