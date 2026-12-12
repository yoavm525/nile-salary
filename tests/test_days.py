"""The daily EZShift entry: groups by time and worker, windows, bar wage. Invented names."""
from datetime import date

import days


def shift(name, start, end, seconds=None):
    return {"source_name": name, "name": None, "start": start, "end": end, "seconds": seconds or 3 * 3600}


def month(*zs):
    return {"days": [{"date": d, "z": "1", "cash_tip": cash, "credit_tip": card, "shifts": s} for d, cash, card, s in zs]}


LADIN = days.LadinWorkers.from_sources([{"name": "גלית", "note": "Ladin"}, {"name": "חן", "note": "Hummus"}], ["עומר כץ"])

# 2026-12-04 is a Friday, 12-06 a Sunday, 12-07 a Monday
DATA = month(
    ("2026-12-04", 100, 300, [
        shift("חן לוי", "2026-12-04T05:40", "2026-12-04T18:30"),       # Friday day: hummus, cut to 06:00-18:00
        shift("גלית", "2026-12-04T20:00", "2026-12-05T02:00"),          # Ladin worker on Friday evening: the bar
        shift("דנה", "2026-12-04T20:00", "2026-12-05T04:00"),           # bar
    ]),
    ("2026-12-07", 0, 200, [
        shift("עומר כץ", "2026-12-07T07:30", "2026-12-07T19:30"),     # Monday day: hauling, 08:00-19:00
        shift("עומר כץ", "2026-12-07T16:30", "2026-12-08T03:30"),     # then the Ladin, 17:00-03:00
        shift("גלית", "2026-12-07T18:00", "2026-12-08T01:00"),          # Ladin
        shift("דנה", "2026-12-07T20:00", "2026-12-08T00:00"),           # bar: 4 h
        shift("דנה", "2026-12-07T19:00", "2026-12-07T19:10", 600),     # under 30 minutes: left out
    ]),
)


def by_day():
    return {d.day: d for d in days.build(DATA, LADIN)}


def test_groups_by_time_and_worker():
    d = by_day()
    fri, mon = d[date(2026, 12, 4)], d[date(2026, 12, 7)]
    assert [s.name for s in fri.of("hummus")] == ["חן לוי"]
    assert [s.name for s in fri.of("bar")] == ["גלית", "דנה"]
    assert [s.name for s in mon.of("hauling")] == ["עומר כץ"]
    assert [s.name for s in mon.of("ladin")] == ["עומר כץ", "גלית"]
    assert [s.name for s in mon.of("bar")] == ["דנה"]


def test_hours_are_cut_to_each_groups_window():
    d = by_day()
    h = d[date(2026, 12, 4)].of("hummus")[0]
    assert (f"{h.start_at:%H:%M}", f"{h.end_at:%H:%M}", h.hours) == ("06:00", "18:00", 12.0)
    assert h.note == "clocked 05:40-18:30"
    mon = d[date(2026, 12, 7)]
    assert (f"{mon.of('hauling')[0].start_at:%H:%M}", f"{mon.of('hauling')[0].end_at:%H:%M}") == ("08:00", "19:00")
    omer = mon.of("ladin")[0]
    assert (f"{omer.start_at:%H:%M}", f"{omer.end_at:%H:%M}", omer.hours) == ("17:00", "03:00", 10.0)
    bar = d[date(2026, 12, 4)].of("bar")[1]
    assert (f"{bar.start_at:%H:%M}", f"{bar.end_at:%H:%M}", bar.note) == ("20:00", "04:00", "")


def test_bar_wage_is_base_plus_tips_per_bar_hour():
    d = by_day()
    fri = d[date(2026, 12, 4)]
    assert fri.tips == 400 and fri.hours("bar") == 14.0
    assert fri.hourly("bar", days.DEFAULT_RATES) == round(50 + 400 / 14, 2)
    assert fri.hourly("hummus", days.DEFAULT_RATES) == 70
    mon = d[date(2026, 12, 7)]
    assert mon.hourly("bar", days.DEFAULT_RATES) == 100.0          # 50 + 200 / 4
    assert mon.hourly("hauling", {"hauling": 65}) == 65


def test_a_shift_after_midnight_belongs_to_the_day_before():
    assert days.work_day(days.datetime(2026, 12, 8, 2, 0)) == date(2026, 12, 7)
    assert days.work_day(days.datetime(2026, 12, 8, 6, 0)) == date(2026, 12, 8)


def test_a_group_changed_by_hand_wins():
    first = days.build(DATA, LADIN)
    s = next(x for x in first[-1].shifts if x.name == "דנה")
    again = {d.day: d for d in days.build(DATA, LADIN, {s.key: "ladin"})}
    moved = again[date(2026, 12, 7)].of("ladin")
    assert "דנה" in [x.name for x in moved]
    assert "group changed by hand" in next(x for x in moved if x.name == "דנה").note


def test_no_clock_out_counts_no_hours():
    data = month(("2026-12-07", 0, 0, [shift("דנה", "2026-12-07T20:00", None, 0)]))
    s = days.build(data, LADIN)[0].shifts[0]
    assert s.hours == 0 and s.note == "no clock-out"


def test_ladin_names_match_first_names():
    assert "גלית שמש" in LADIN and "עומר" in LADIN and "עומר כץ" in LADIN
    assert "חן לוי" not in LADIN and "דנה" not in LADIN


def test_settings_remember_rates_and_changes(tmp_path):
    s = days.Settings(tmp_path / "days.json")
    s.rates["hummus"] = 72
    s.overrides["x|2026-12-07T20:00"] = "ladin"
    s.save()
    again = days.Settings(tmp_path / "days.json")
    assert again.rates["hummus"] == 72 and again.rates["bar"] == 50
    assert again.overrides == {"x|2026-12-07T20:00": "ladin"}


def test_a_short_afternoon_job_is_a_day_shift():
    assert days.group_of(days.datetime(2026, 12, 1, 16, 4), date(2026, 12, 1), False, days.datetime(2026, 12, 1, 16, 52)) == "hauling"
    assert days.group_of(days.datetime(2026, 12, 5, 16, 0), date(2026, 12, 5), False, days.datetime(2026, 12, 5, 18, 10)) == "hummus"
    assert days.group_of(days.datetime(2026, 12, 1, 16, 50), date(2026, 12, 1), False, days.datetime(2026, 12, 2, 3, 0)) == "bar"


def test_saved_hours_win_for_the_bar_and_differences_are_shown():
    data = month(("2026-12-07", 0, 200, [
        {**shift("דנה", "2026-12-07T20:00", "2026-12-08T00:00"), "name": "Dana"},
        {**shift("יעל", "2026-12-07T20:00", "2026-12-08T02:00"), "name": "Yael"}]))
    data["saved"] = {"2026-12-07": [{"name": "Dana", "hours": 4.0, "hourly_wage": 70.0},
                                    {"name": "Yael", "hours": 5.0, "hourly_wage": 70.0},
                                    {"name": "Noa", "hours": 3.0, "hourly_wage": 70.0}]}
    d = days.build(data, LADIN)[0]
    assert d.hourly("bar", days.DEFAULT_RATES) == 70.0
    by = {s.roster: s for s in d.of("bar")}
    assert by["Dana"].note == ""
    assert "nile-manager has 5 h" in by["Yael"].note
    assert not by["Noa"].clocked and by["Noa"].hours == 3.0 and "no clock times" in by["Noa"].note


def test_a_short_hauling_job_counts_but_a_test_clock_in_does_not():
    data = month(("2026-12-08", 0, 0, [
        shift("אורי", "2026-12-08T16:19", "2026-12-08T16:35", 1003),     # 16 minutes of hauling
        shift("יואב", "2026-12-08T16:54", "2026-12-08T16:57", 205),      # a test clock-in
        shift("דנה", "2026-12-08T20:00", "2026-12-08T20:20", 1200)]))    # 20 minutes at the bar: a mistake
    d = days.build(data, LADIN)[0]
    assert [(s.name, s.group, s.hours) for s in d.shifts] == [("אורי", "hauling", 0.27)]
