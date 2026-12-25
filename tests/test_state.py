"""What is remembered between runs."""

import json
import subprocess
import sys
from dataclasses import asdict, replace

import pytest

from claude_usage.placement import Display, Edge, Rect
from claude_usage.ui.state import Design, Layer, Measure, StripState, Theme, load_state, migrate, save_state

MAIN = Display("main", Rect(0, 0, 1600, 900), Rect(0, 0, 1600, 860), primary=True)
LEFT = Display("left", Rect(-1200, 100, 1200, 800), Rect(-1200, 100, 1200, 800))
CHANGED = StripState(Design.WIDE, "left", Edge.TOP, 0.123456789, -5, 70, Layer.BEHIND, Theme.LIGHT, Measure.TOKENS, 90)


def test_defaults():
    s = StripState()
    assert (s.design, s.display, s.edge, s.along, s.x, s.y) == (Design.SLIVER, "", Edge.RIGHT, 0, 0, 0)
    assert (s.layer, s.theme, s.measure, s.range_days) == (Layer.TOP, Theme.DARK, Measure.COST, 30)


def test_saved_state_is_read_back(tmp_path):
    path = tmp_path / "new folder" / "state.json"
    save_state(path, CHANGED)
    assert load_state(path) == CHANGED
    save_state(path, StripState())
    assert load_state(path) == StripState()
    assert [p.name for p in path.parent.iterdir()] == ["state.json"]


@pytest.mark.parametrize("text", [None, "", "{", "[1]", "null", "[" * 100_000])
def test_missing_or_broken_file_gives_the_defaults(tmp_path, text):
    path = tmp_path / "state.json"
    if text is not None:
        path.write_text(text)
    assert load_state(path) == StripState()


def test_file_that_is_not_text(tmp_path):
    path = tmp_path / "state.json"
    path.write_bytes(b"\xff\xfe\x00")
    assert load_state(path) == StripState()
    assert load_state(tmp_path) == StripState()  # a folder


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("design", "compact"),
        ("design", ["wide"]),
        ("display", 3),
        ("edge", None),
        ("along", 1.5),
        ("along", -0.1),
        ("along", float("nan")),
        ("along", True),
        ("along", "0.5"),
        ("x", 1.5),
        ("x", True),
        ("y", 2**31),
        ("layer", "reserve"),
        ("theme", ""),
        ("measure", 1),
        ("range_days", 31),
        ("range_days", "30"),
    ],
)
def test_an_invalid_value_alone_falls_back(tmp_path, name, value):
    path = tmp_path / "state.json"
    path.write_text(json.dumps(asdict(CHANGED) | {name: value, "unknown": 1}))
    assert load_state(path) == replace(CHANGED, **{name: getattr(StripState(), name)})


def test_failure_to_save_is_logged_not_raised(tmp_path, caplog):
    (tmp_path / "file").write_text("")
    save_state(tmp_path / "file" / "state.json", CHANGED)
    assert "Could not save" in caplog.text


@pytest.mark.parametrize("pinned", [True, False])
def test_file_of_an_older_version_keeps_place_and_range(tmp_path, pinned):
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"x": -1000, "y": 250, "compact": True, "pinned": pinned, "range_days": 7}))
    expected = StripState(display="left", edge=Edge.FLOAT, x=200, y=150, range_days=7)
    assert load_state(path, (MAIN, LEFT)) == expected
    assert load_state(path).edge is Edge.FLOAT


def test_migrating_what_is_not_usable():
    displays = (MAIN, LEFT)
    assert migrate({}, displays) == StripState()
    assert migrate({"x": 5, "range_days": 8}, displays) == StripState()
    assert migrate({"x": "5", "y": 5, "range_days": 90}, displays) == StripState(range_days=90)
    assert migrate({"x": 40, "y": 50}, ()) == StripState(edge=Edge.FLOAT, x=40, y=50)
    assert migrate({"x": 9000, "y": 50}, displays).display == "main"  # the nearest one


def test_no_qt_is_needed():
    code = (
        "import sys, claude_usage.ui.state, claude_usage.details, claude_usage.win32.glass, "
        "claude_usage.win32.messages, claude_usage.win32.monitors, claude_usage.win32.zorder; "
        "sys.exit(any(m.startswith('PySide6') for m in sys.modules))"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_absurdly_large_number_falls_back(tmp_path):
    path = tmp_path / "state.json"
    path.write_text('{"edge": "left", "along": 1' + "0" * 400 + "}", encoding="utf-8")
    state = load_state(path)
    assert (state.edge, state.along) == (Edge.LEFT, StripState().along)
