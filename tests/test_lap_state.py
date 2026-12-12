"""Live lap state (the overlay's "is this lap still valid?") and per-session statistics."""

import pytest

from recorder.config import Config
from recorder.lap_detector import (
    LAP_INVALID, LAP_NONE, LAP_PARTIAL, LAP_PIT, LAP_VALID, LapDetector, LapState,
)
from recorder.recording import LapRecorder
from recorder.session_detector import EventKind, SessionEvent
from recorder.telemetry_sampler import Sample

from data_helpers import CHANNELS, make_info, record_stream
from stream import Stream, drive

LAP = 90_000
TICKS = LAP // 50


def states(det, samples):
    out = []
    for s in samples:
        det.observe(s)
        out.append(det.current_state())
    return out


def test_no_lap_in_progress_has_no_state():
    assert LapDetector(Config()).current_state() == LapState(LAP_NONE, "")


def test_a_clean_lap_is_valid_all_the_way_including_across_the_line():
    seen = states(LapDetector(Config()), drive(Stream(LAP), 2 * TICKS + 20))
    assert {s.state for s in seen} == {LAP_VALID}


def test_more_tyres_out_than_allowed_makes_the_lap_invalid_and_the_next_lap_starts_clean():
    det = LapDetector(Config())  # max_tyres_out = 2
    seen = states(det, drive(Stream(LAP), 2 * TICKS, mod=lambda i: {"tyres_out": 3} if 100 <= i < 110 else {}))
    assert seen[99].state == LAP_VALID
    assert seen[105] == LapState(LAP_INVALID, "track limits")
    assert seen[TICKS - 2].state == LAP_INVALID  # stays invalid until the line
    assert seen[TICKS + 30].state == LAP_VALID  # the next lap is a fresh start


def test_exactly_the_allowed_number_of_tyres_out_is_still_valid():
    seen = states(LapDetector(Config()), drive(Stream(LAP), 300, mod=lambda i: {"tyres_out": 2}))
    assert {s.state for s in seen} == {LAP_VALID}


def test_a_penalty_added_during_the_lap_makes_it_invalid():
    seen = states(LapDetector(Config()), drive(Stream(LAP), 300, mod=lambda i: {"penalty_time_s": 0.0 if i < 100 else 5.0}))
    assert seen[50].state == LAP_VALID and seen[150] == LapState(LAP_INVALID, "penalty")


def test_a_penalty_that_was_already_there_is_not_this_laps_fault():
    seen = states(LapDetector(Config()), drive(Stream(LAP), 300, mod=lambda i: {"penalty_time_s": 5.0}))
    assert {s.state for s in seen} == {LAP_VALID}


def test_the_pit_lane_is_reported_as_a_pit_lap():
    seen = states(LapDetector(Config()), drive(Stream(LAP), 200, mod=lambda i: {"in_pit_lane": True} if i >= 20 else {}))
    assert seen[10].state == LAP_VALID and seen[100].state == LAP_PIT


def test_joining_mid_lap_is_reported_as_partial_after_a_few_samples():
    stream = Stream(LAP, counter=3, t0=40_000, spawn=40_000)
    seen = states(LapDetector(Config()), drive(stream, 200))
    assert seen[2].state == LAP_VALID  # too early to tell: not alarming
    assert seen[20].state == LAP_PARTIAL
    assert seen[-1].state == LAP_PARTIAL


def test_a_standing_start_a_second_late_is_not_partial():
    stream = Stream(LAP, t0=1_900, spawn=1_900)
    assert {s.state for s in states(LapDetector(Config()), drive(stream, 100))} == {LAP_VALID}


def test_a_timer_still_high_from_the_previous_lap_at_the_line_is_not_partial():
    # the game's timer can lag the counter at the line; the lap must still read as valid
    stream = Stream(LAP, early_reset=3)
    seen = states(LapDetector(Config()), drive(stream, 2 * TICKS + 20))
    assert LAP_PARTIAL not in {s.state for s in seen}


# -- session statistics (what the overlay shows) --------------------------------------------------


def recorder_for(tmp_path):
    rec = LapRecorder(Config(), tmp_path, CHANNELS)
    info = make_info()
    rec.on_event(SessionEvent(EventKind.SESSION_STARTED, info))
    return rec, info


def run(rec, info, stream, ticks, mod=None):
    for values in drive(stream, ticks, mod):
        rec.on_sample(Sample(values, 0, 0), info)


def test_session_statistics_count_saved_laps_and_track_the_fastest(tmp_path):
    rec, info = recorder_for(tmp_path)
    assert (rec.session_kept, rec.session_best_ms) == (0, None)
    run(rec, info, Stream([95_000, 90_000, 92_000, 91_000]), (95_000 + 90_000 + 92_000) // 50 + 30)
    assert rec.session_kept == 3
    assert rec.session_best_ms == 90_000
    assert rec.kept == 3


def test_discarded_laps_are_not_counted_in_the_session(tmp_path):
    rec, info = recorder_for(tmp_path)
    run(rec, info, Stream(LAP), 2 * TICKS + 10, mod=lambda i: {"tyres_out": 4} if i < 50 else {})  # lap 1 off track
    assert rec.discarded == 1 and rec.session_kept == 1 and rec.kept == 1


def test_a_new_session_starts_the_statistics_again_but_totals_keep_counting(tmp_path):
    rec, info = recorder_for(tmp_path)
    run(rec, info, Stream(LAP), 2 * TICKS + 10)
    assert rec.session_kept == 2
    rec.on_event(SessionEvent(EventKind.SESSION_ENDED, info, reason="status_off"))
    rec.on_event(SessionEvent(EventKind.SESSION_STARTED, make_info(session_id="second")))
    assert (rec.session_kept, rec.session_best_ms) == (0, None)
    assert rec.kept == 2


def test_the_live_lap_state_follows_the_session(tmp_path):
    rec, info = recorder_for(tmp_path)
    assert rec.lap_state().state == LAP_NONE  # nothing driven yet
    run(rec, info, Stream(LAP), 100)
    assert rec.lap_state().state == LAP_VALID
    rec.on_event(SessionEvent(EventKind.SESSION_ENDED, info, reason="status_off"))
    assert rec.lap_state().state == LAP_NONE


# -- restart during lap 1: the lap counter stays 0, only the lap timer jumps back -----------------

def _restart_in_lap_one(tyres_out_before=3, before_ticks=600):
    first = drive(Stream(LAP), before_ticks, mod=lambda i: {"tyres_out": tyres_out_before} if i > 300 else {})
    return first, drive(Stream(LAP), TICKS + 20)


def test_a_restart_in_lap_one_does_not_carry_the_invalid_flag_into_the_new_lap():
    first, second = _restart_in_lap_one()
    det = LapDetector(Config())
    seen = states(det, first)
    assert seen[-1].state == LAP_INVALID
    seen = states(det, second)
    assert seen[0].state == LAP_INVALID  # not yet known to be a restart: the first few samples
    assert all(s.state == LAP_VALID for s in seen[8:])  # confirmed: valid again straight away


def test_a_restart_in_lap_one_discards_the_old_lap_and_keeps_the_new_one():
    first, second = _restart_in_lap_one()
    det = LapDetector(Config())
    results = []
    for s in first + second:
        results.extend(det.observe(s))
    assert [(r.run, r.number, r.kept, r.reason) for r in results] == [
        (1, 1, False, "session_restart"), (2, 1, True, None),
    ]
    assert results[1].lap_time_ms == LAP and det.restarts_seen == 1
    assert results[1].evidence["max_tyres_out"] == 0
    assert results[1].samples[0]["lap_time_ms"] <= 100  # nothing of the old run in the new lap


def test_the_timer_resetting_early_at_a_lap_boundary_is_not_a_restart():
    for early in (1, 2, 3):
        det = LapDetector(Config())
        results = []
        for s in drive(Stream(LAP, early_reset=early), 3 * TICKS + 10):
            results.extend(det.observe(s))
        assert [r.kept for r in results] == [True, True, True], early
        assert det.restarts_seen == 0


def test_a_timer_still_high_from_the_previous_lap_at_the_start_is_not_a_restart():
    det = LapDetector(Config())
    samples = drive(Stream(LAP), 2 * TICKS + 10)
    samples[TICKS]["lap_time_ms"] = LAP - 20  # first sample of lap 2 still shows lap 1's timer
    results = []
    for s in samples:
        results.extend(det.observe(s))
    assert det.restarts_seen == 0 and all(r.kept for r in results)


def test_a_restart_in_lap_one_is_counted_in_session_json_and_the_new_lap_is_saved(tmp_path):
    from pathlib import Path
    import json

    first, second = _restart_in_lap_one()
    rec = LapRecorder(Config(), tmp_path, CHANNELS)
    info = make_info()
    rec.on_event(SessionEvent(EventKind.SESSION_STARTED, info))
    for values in first + second:
        rec.on_sample(Sample(values, 0, 0), info)
    rec.on_event(SessionEvent(EventKind.SESSION_ENDED, info, reason="status_off"))
    (session_json,) = Path(tmp_path).rglob("session.json")
    doc = json.loads(session_json.read_text())
    assert doc["restarts"] == 1
    assert [(e["run"], e["number"]) for e in doc["laps"]] == [(2, 1)]
    assert (1, "session_restart") in [(d["run"], d["reason"]) for d in doc["discarded"]]
    assert rec.session_kept == 1 and rec.session_best_ms == LAP
