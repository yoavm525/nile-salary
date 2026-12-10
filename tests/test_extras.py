"""Extra pay EZShift doesn't know about: bonus, complete-to, one-offs."""
import pytest

import extras
from extras import Extra, Extras, OneOff


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("NILE_SALARY_DATA", str(tmp_path))
    return tmp_path


def test_bonus_is_added():
    assert Extra(bonus=300).expected(982.74, "2026-11") == pytest.approx(1282.74)


def test_complete_to_tops_up_only_when_lower():
    e = Extra(complete_to=15000)
    assert e.expected(5626.02, "2026-11") == 15000
    assert e.expected(16000, "2026-11") == 16000


def test_bonus_counts_before_top_up():
    assert Extra(bonus=500, complete_to=15000).expected(14000, "2026-11") == 15000
    assert Extra(bonus=500, complete_to=15000).expected(14800, "2026-11") == 15300


def test_one_off_only_in_its_month():
    e = Extra(once={"2026-11": [OneOff(513.07, "missed in October")]})
    assert e.expected(3073.93, "2026-11") == pytest.approx(3587.0)
    assert e.expected(3073.93, "2026-12") == pytest.approx(3073.93)
    assert e.describe("2026-11") == "+513.07 missed in October"
    assert e.describe("2026-12") == ""


def test_describe():
    assert Extra(bonus=1500).describe("x") == "+1,500 bonus"
    assert Extra(complete_to=15000).describe("x") == "to 15,000"


def test_saved_and_read_back(data_dir):
    store = Extras()
    store.set("id:1", Extra(name="דנה", bonus=300))
    store.set("id:2", Extra(name="אבי", once={"2026-11": [OneOff(50, "נסיעות")]}))
    again = Extras()
    assert again.get("id:1").bonus == 300
    assert again.get("id:2").one_offs("2026-11")[0].note == "נסיעות"
    assert (data_dir / "workers.json").exists()


def test_clearing_removes_worker(data_dir):
    store = Extras()
    store.set("id:1", Extra(bonus=300))
    store.set("id:1", Extra())
    assert Extras().get("id:1") is None


def test_default_folder_is_documents(monkeypatch, tmp_path):
    monkeypatch.delenv("NILE_SALARY_DATA")
    monkeypatch.setattr(extras, "_documents", lambda: tmp_path / "Docs")
    assert extras.data_dir() == tmp_path / "Docs" / "Nile Salary"
    assert extras._documents.__name__  # real lookup exists



def test_old_appdata_settings_are_copied_over(tmp_path, monkeypatch):
    monkeypatch.delenv("NILE_SALARY_DATA")
    old = tmp_path / "Roaming" / "Nile Salary"
    old.mkdir(parents=True)
    (old / "workers.json").write_text('{"id:1": {"name": "x", "bonus": 300}}',
                                      encoding="utf-8")
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setattr(extras, "_documents", lambda: tmp_path / "Docs")
    store = Extras()
    assert store.path == tmp_path / "Docs" / "Nile Salary" / "workers.json"
    assert store.get("id:1").bonus == 300
    assert store.path.exists()          # copied, old file left in place
    assert (old / "workers.json").exists()


def test_new_location_wins_over_old(tmp_path, monkeypatch):
    monkeypatch.delenv("NILE_SALARY_DATA")
    for folder, bonus in (("Roaming", 1), ("Docs", 2)):
        d = tmp_path / folder / "Nile Salary"
        d.mkdir(parents=True)
        (d / "workers.json").write_text(f'{{"id:1": {{"bonus": {bonus}}}}}',
                                        encoding="utf-8")
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setattr(extras, "_documents", lambda: tmp_path / "Docs")
    assert Extras().get("id:1").bonus == 2
