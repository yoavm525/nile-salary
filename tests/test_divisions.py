"""Divisions: categories, assigning workers, subfolders on split."""
import pymupdf as fitz
import pytest

import splitter
from divisions import DEFAULT_CATEGORIES, Divisions
from test_splitter import pdf  # noqa: F401  (fixture)


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("NILE_SALARY_DATA", str(tmp_path / "data"))


def test_starts_with_default_divisions():
    assert Divisions().categories == ["שחורי", "אוגנדה", "חומוס", "הנהלה"]
    assert DEFAULT_CATEGORIES[0] == "שחורי"


def test_assign_save_and_reload():
    d = Divisions()
    d.assign([("id:1", "דנה"), ("id:2", "אבי")], "אוגנדה")
    d.assign([("id:2", "אבי")], "חומוס")
    again = Divisions()
    assert again.of("id:1") == "אוגנדה"
    assert again.of("id:2") == "חומוס"
    assert again.count("אוגנדה") == 1
    again.assign([("id:1", "דנה")], None)
    assert Divisions().of("id:1") is None


def test_add_rename_delete_move():
    d = Divisions()
    d.add("מטבח")
    with pytest.raises(ValueError):
        d.add("מטבח")
    with pytest.raises(ValueError):
        d.add("   ")
    d.assign([("id:1", "דנה")], "מטבח")
    d.rename("מטבח", "מטבח ראשי")
    assert Divisions().of("id:1") == "מטבח ראשי"
    d.move("מטבח ראשי", -10)
    assert Divisions().categories[0] == "מטבח ראשי"
    d.remove("מטבח ראשי")
    again = Divisions()
    assert "מטבח ראשי" not in again.categories
    assert again.of("id:1") is None


def test_name_is_a_valid_folder_name():
    assert Divisions().add('a/b:"c"') == "a-b-״c״"


def test_deleting_all_divisions_is_kept():
    d = Divisions()
    for c in list(d.categories):
        d.remove(c)
    assert Divisions().categories == []


def test_split_into_division_folders(pdf, tmp_path):
    slips = splitter.read_slips(pdf)
    names = splitter.plan_names(slips)
    targets = [f"אוגנדה/{names[0]}", names[1]]     # second worker: no division
    out = tmp_path / "out"
    written = splitter.split(pdf, slips, targets, out_dir=out, png=True)
    rel = sorted(str(p.relative_to(out)).replace("\\", "/") for p in written)
    assert rel == sorted([
        "אוגנדה/2026_11_דנה_כהן לוי.pdf", "אוגנדה/2026_11_דנה_כהן לוי.png",
        "אוגנדה/2026_11_דנה_כהן לוי_p2.png",
        "2026_11_אבי רון_ישראלי.pdf", "2026_11_אבי רון_ישראלי.png",
        "2026_11_אבי רון_ישראלי_p2.png"])
    assert fitz.open(out / "אוגנדה" / names[0]).page_count == 2


def test_png_only_into_division_folder(pdf, tmp_path):
    slips = splitter.read_slips(pdf)
    names = splitter.plan_names(slips)
    targets = [f"חומוס/{names[0]}", names[1]]
    out = tmp_path / "out"
    written = splitter.split(pdf, slips, targets, out_dir=out, png=True, pdf=False)
    rel = sorted(str(p.relative_to(out)).replace("\\", "/") for p in written)
    assert rel == sorted([
        "חומוס/2026_11_דנה_כהן לוי.png", "חומוס/2026_11_דנה_כהן לוי_p2.png",
        "2026_11_אבי רון_ישראלי.png", "2026_11_אבי רון_ישראלי_p2.png"])
    assert not list(out.rglob("*.pdf"))
    assert splitter.output_names(slips, targets, png=True, pdf=False) == [
        str(p.relative_to(out)).replace("\\", "/") for p in written]
