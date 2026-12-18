"""Sector times when the game skips a sector (seen on a modded Abu Dhabi: the index goes 0 -> 2)."""

import json
import shutil
import sys
from pathlib import Path

from recorder.lapindex import build
from recorder.sectors import sector_times

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "data"

LAP = 91_068
# What the real lap looked like: index 0 for 15.8 s, then 2 to the end; the last-sector reading
# shows 15749 when the index jumps and 28649 when the lap ends. Nothing is reported for the middle.
ROWS = (
    [(0, 29_484)] * 300 + [(0, 29_484), (2, 15_749)] + [(2, 15_749)] * 1500
)


def test_a_skipped_middle_sector_is_the_lap_time_minus_the_other_two():
    assert sector_times(ROWS, 28_649, LAP) == [15_749, 46_670, 28_649]
    assert sum(sector_times(ROWS, 28_649, LAP)) == LAP


def test_normal_laps_are_read_as_before():
    rows = [(0, 30_000)] * 10 + [(1, 30_000), (1, 29_000)] + [(1, 29_000)] * 10 + [(2, 29_000), (2, 31_000)] + [(2, 31_000)] * 10
    assert sector_times(rows, 30_000, 90_000) == [29_000, 31_000, 30_000]


def test_a_lap_reading_is_never_guessed_when_two_sectors_are_missing():
    assert sector_times(ROWS, None, LAP) == [15_749, None, None]
    assert sector_times([(0, None)] * 5 + [(2, None)] * 5, 28_649, LAP) == [None, None, 28_649]


def test_a_derived_sector_must_be_positive():
    assert sector_times(ROWS, 28_649, 30_000) == [15_749, None, 28_649]  # lap shorter than its sectors: nonsense, left empty


def test_two_sector_tracks_keep_two_sectors():
    rows = [(0, 40_000)] * 10 + [(1, 40_000), (1, 38_000)] + [(1, 38_000)] * 10
    assert sector_times(rows, 52_000, 90_000) == [38_000, 52_000]


def test_no_sector_index_means_no_sectors():
    assert sector_times([(None, None)] * 5, None, LAP) == []
    assert sector_times([], 5, LAP) == [5]


def _scratch_with_old_style_lap(tmp_path):
    shutil.copytree(FIXTURE, tmp_path / "data")
    lap_file = sorted((tmp_path / "data").glob("practice/**/lap_*.json"))[0]
    doc = json.loads(lap_file.read_text())
    cols, rows = doc["columns"], doc["samples"]
    si, ti = cols.index("sector_index"), cols.index("last_sector_time_ms")
    lap_time = doc["lap"]["lap_time_ms"]
    first, last = 20_000, 30_000
    for n, row in enumerate(rows):
        row[si] = 0 if n < 8 else 2
        row[ti] = 29_000 if n < 8 else first
    doc["lap"]["sector_times_ms"] = [last]  # how the old recorder stored such a lap
    lap_file.write_text(json.dumps(doc))
    return tmp_path / "data", lap_time, first, last


def test_the_index_completes_old_files_from_their_samples(tmp_path):
    data, lap_time, first, last = _scratch_with_old_style_lap(tmp_path)
    index = build(data)
    lap = next(x for x in index["laps"] if x["lap_time_ms"] == lap_time)
    assert lap["sector_times_ms"] == [first, lap_time - first - last, last]


def test_complete_files_are_left_exactly_as_recorded(tmp_path):
    shutil.copytree(FIXTURE, tmp_path / "data")
    stored = {}
    for f in (tmp_path / "data").glob("practice/**/lap_*.json"):
        doc = json.loads(f.read_text())
        stored[doc["lap"]["lap_id"]] = doc["lap"]["sector_times_ms"]
    assert all(len(v) == 3 for v in stored.values())
    index = build(tmp_path / "data")
    assert {x["lap_id"]: x["sector_times_ms"] for x in index["laps"]} == stored
