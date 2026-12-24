import runpy
from pathlib import Path

notes = runpy.run_path(str(Path(__file__).resolve().parent.parent / "scripts" / "release_notes.py"))

TEXT = "# 1.1.0-dev2\n\n## Fixed\n- New thing\n\n# 1.0.0\n\n## Added\n- Old thing\n"


def test_rename_retitles_only_the_top_section(tmp_path):
    f = tmp_path / "RELEASE_NOTES.md"
    f.write_text(TEXT, encoding="utf-8")
    notes["rename"]("1.1.0", f)
    assert f.read_text(encoding="utf-8") == TEXT.replace("# 1.1.0-dev2", "# 1.1.0")


def test_start_adds_an_empty_section_on_top_once(tmp_path):
    f = tmp_path / "RELEASE_NOTES.md"
    f.write_text("# 1.0.0\n\n- Old thing\n", encoding="utf-8")
    notes["start"]("1.0.1-dev0", f)
    notes["start"]("1.0.1-dev0", f)
    assert f.read_text(encoding="utf-8") == "# 1.0.1-dev0\n\n# 1.0.0\n\n- Old thing\n"


def test_top_returns_the_newest_section_without_its_heading(tmp_path):
    f = tmp_path / "RELEASE_NOTES.md"
    f.write_text(TEXT, encoding="utf-8")
    assert notes["top"](f) == "## Fixed\n- New thing\n"


def test_current_version_reads_bumpversion_config():
    import tomllib

    root = Path(__file__).resolve().parent.parent
    expected = tomllib.loads((root / ".bumpversion.toml").read_text(encoding="utf-8"))["tool"]["bumpversion"]
    assert notes["current_version"]() == expected["current_version"]
