"""The overlay: what it says for each situation (pure) and the real window (needs a display)."""

import json
import os

import pytest

from recorder import overlay
from recorder.lap_detector import LAP_INVALID, LAP_NONE, LAP_PARTIAL, LAP_PIT, LAP_VALID
from recorder.overlay import BAD, GOOD, MUTED, NEUTRAL, WARN, Row, overlay_rows
from recorder.service import IDLE, PAUSED, PROBLEM, RECORDING, WAITING, Status


def status(state=RECORDING, **over):
    base = dict(state=state, text="", detail="", in_session=state == RECORDING)
    base.update(over)
    return Status(**base)


def rows(**kw):
    return {r.label: r for r in overlay_rows(status(**kw))}


def test_there_are_exactly_four_rows_in_a_fixed_order():
    assert [r.label for r in overlay_rows(status())] == ["STATE", "BEST", "LAPS", "LAP"]


@pytest.mark.parametrize("state,text,tone", [
    (RECORDING, "Recording", GOOD),
    (WAITING, "Waiting for game", MUTED),
    (IDLE, "No Practice/Race", MUTED),
    (PAUSED, "Paused", WARN),
    (PROBLEM, "Problem: see log", BAD),
])
def test_application_state(state, text, tone):
    assert rows(state=state)["STATE"] == Row("STATE", text, tone)


def test_fastest_lap_and_valid_lap_count_of_the_session():
    r = rows(session_kept=3, session_best_ms=123_942)
    assert r["BEST"] == Row("BEST", "2:03.942", NEUTRAL)
    assert r["LAPS"] == Row("LAPS", "3", NEUTRAL)


def test_a_session_without_laps_shows_zero_and_no_best_time():
    r = rows(session_kept=0, session_best_ms=None)
    assert r["BEST"].value == "–" and r["BEST"].tone == MUTED
    assert r["LAPS"].value == "0"


def test_without_a_session_laps_and_best_are_dashes():
    r = {x.label: x for x in overlay_rows(status(WAITING))}
    assert r["BEST"].value == "–" and r["LAPS"].value == "–" and r["LAP"].value == "–"


@pytest.mark.parametrize("lap_state,reason,text,tone", [
    (LAP_VALID, "", "Valid", GOOD),
    (LAP_INVALID, "track limits", "Invalid · track limits", BAD),
    (LAP_INVALID, "penalty", "Invalid · penalty", BAD),
    (LAP_INVALID, "", "Invalid", BAD),
    (LAP_PIT, "", "Pit lap · not counted", MUTED),
    (LAP_PARTIAL, "", "Joined mid-lap · not counted", WARN),
    (LAP_NONE, "", "–", MUTED),
])
def test_current_lap_state(lap_state, reason, text, tone):
    assert rows(lap_state=lap_state, lap_reason=reason)["LAP"] == Row("LAP", text, tone)


def test_the_lap_row_is_only_live_while_recording():
    assert rows(state=PAUSED, lap_state=LAP_VALID)["LAP"].value == "–"


# -- remembered position ---------------------------------------------------------------------------


def test_position_round_trip_and_bad_files(tmp_path):
    f = tmp_path / "overlay-position.json"
    overlay.save_position(f, 120, 80)
    assert overlay.load_position(f, (1920, 1080)) == (120, 80)
    f.write_text("{not json")
    assert overlay.load_position(f, (1920, 1080)) is None
    f.write_text(json.dumps({"x": "a"}))
    assert overlay.load_position(f, (1920, 1080)) is None
    assert overlay.load_position(tmp_path / "missing.json", (1920, 1080)) is None
    assert overlay.load_position(None, (1920, 1080)) is None


def test_a_saved_position_off_the_screen_is_ignored(tmp_path):
    f = tmp_path / "p.json"
    overlay.save_position(f, 5000, 100)  # e.g. a second monitor that is gone
    assert overlay.load_position(f, (1920, 1080)) is None
    overlay.save_position(f, -300, 100)
    assert overlay.load_position(f, (1920, 1080)) is None


def test_saving_the_position_to_an_unwritable_place_does_not_raise(tmp_path):
    overlay.save_position(tmp_path / "no" / "such" / "dir" / "p.json", 1, 2)


# -- the real window (skipped without tkinter or a display) ------------------------------------------


@pytest.fixture
def window_factory(tmp_path):
    tk = pytest.importorskip("tkinter", reason="tkinter is not installed")
    if os.name != "nt" and not os.environ.get("DISPLAY"):
        pytest.skip("no display (run under xvfb-run to exercise the window)")
    made = []

    def make(get_rows, **kw):
        try:
            win = overlay.Overlay(get_rows, position_file=tmp_path / "pos.json", **kw)
        except tk.TclError as exc:
            pytest.skip(f"no usable display: {exc}")
        made.append(win)
        return win

    yield make
    for w in made:
        w.close()


def test_the_window_shows_the_rows_and_updates_only_when_they_change(window_factory):
    current = [overlay_rows(status(session_kept=1, session_best_ms=90_000, lap_state=LAP_VALID))]
    win = window_factory(lambda: current[0])
    assert [win.text(k) for k in ("STATE", "BEST", "LAPS", "LAP")] == ["RECORDING", "1:30.000", "1", "VALID"]
    assert win.colour("STATE") == overlay.COLOURS[GOOD] and win.colour("LAP") == overlay.COLOURS[GOOD]
    assert win.colour("BEST") == overlay.BEST_COLOUR  # session best is purple, as on a timing screen

    current[0] = overlay_rows(status(session_kept=1, session_best_ms=90_000, lap_state=LAP_INVALID, lap_reason="track limits"))
    win.step()
    assert win.text("LAP") == "INVALID · TRACK LIMITS"
    assert win.colour("LAP") == overlay.COLOURS[BAD]


def test_before_any_lap_the_best_time_and_count_are_placeholders(window_factory):
    win = window_factory(lambda: overlay_rows(status(WAITING)))
    assert win.text("BEST") == "–:––.–––" and win.text("LAPS") == "–" and win.text("LAP") == "–"


def test_the_pill_grows_with_its_text_and_stays_inside_the_window(window_factory):
    rows = [overlay_rows(status(lap_state=LAP_VALID)), overlay_rows(status(lap_state=LAP_PIT))]
    current = [rows[0]]
    win = window_factory(lambda: current[0])
    win.root.update()
    short = win.canvas.bbox(win._pill)
    current[0] = rows[1]
    win.step()
    long = win.canvas.bbox(win._pill)
    assert long[0] < short[0] and long[2] == short[2] and long[0] > 60 and long[2] <= overlay.WIDTH


def test_the_window_is_borderless_and_asks_to_stay_on_top(window_factory):
    win = window_factory(lambda: overlay_rows(status()))
    win.root.update()
    assert win.root.overrideredirect() in (True, 1)
    try:
        assert bool(win.root.attributes("-topmost"))
    except Exception:  # a display without window-manager support for the attribute
        pytest.skip("this display does not report -topmost")


def test_hide_and_show(window_factory):
    hidden = []
    win = window_factory(lambda: overlay_rows(status()), on_hide=lambda: hidden.append(True))
    assert win.visible
    win._hide_clicked(None)  # a right-click
    assert not win.visible and hidden == [True]
    win.set_visible(True)
    assert win.visible


def test_the_window_starts_hidden_when_asked(window_factory):
    win = window_factory(lambda: overlay_rows(status()), visible=False)
    assert not win.visible


def test_dragging_saves_the_new_position(window_factory, tmp_path):
    win = window_factory(lambda: overlay_rows(status()))

    class E:  # a mouse event
        def __init__(self, x, y):
            self.x_root, self.y_root = x, y

    win.root.update()
    start_x, start_y = win.root.winfo_x(), win.root.winfo_y()
    win._press(E(start_x + 5, start_y + 5))
    win._move(E(start_x + 105, start_y + 55))
    win.root.update()
    win._release(E(0, 0))
    saved = json.loads((tmp_path / "pos.json").read_text())
    assert (saved["x"], saved["y"]) == (start_x + 100, start_y + 50)


def test_mix_blends_colours():
    assert overlay.mix("#000000", "#ffffff", 0.5) == "#808080"
    assert overlay.mix("#102030", "#102030", 0.7) == "#102030"
    assert overlay.mix("#ff0000", "#0000ff", 0) == "#ff0000" and overlay.mix("#ff0000", "#0000ff", 1) == "#0000ff"
