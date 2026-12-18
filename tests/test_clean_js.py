"""Display clean-up of telemetry (site/clean.js), run with node. Skipped where node is missing."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def gears(sequence, period=50):
    """Gear numbers -> what the function wants, and back to gear numbers."""
    points = [{"t": i * period, "y": g} for i, g in enumerate(sequence)]
    script = f"const C = require({json.dumps(str(ROOT / 'site' / 'clean.js'))}); console.log(JSON.stringify(C.dropShiftNeutrals({json.dumps(points)})));"
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True, timeout=30)
    return [p["y"] for p in json.loads(out.stdout)]


def test_a_neutral_sample_inside_a_downshift_is_dropped():
    assert gears([8, 8, 0, 7, 7, 6]) == [8, 8, 7, 7, 6]


def test_two_samples_of_neutral_in_a_shift_are_dropped_too():
    assert gears([6, 6, 0, 0, 5, 5]) == [6, 6, 5, 5]


def test_several_glitches_in_a_row_are_all_dropped():
    # the real lap: 6, N, 5, 5, 5, N, 4
    assert gears([6, 0, 5, 5, 5, 0, 4]) == [6, 5, 5, 5, 4]


def test_a_real_neutral_is_kept():
    stop = [3, 3] + [0] * 40 + [1, 1]  # two seconds standing still
    assert gears(stop) == stop


def test_neutral_at_the_start_or_end_of_a_lap_is_kept():
    assert gears([0, 0, 1, 2]) == [0, 0, 1, 2]
    assert gears([5, 4, 0]) == [5, 4, 0]


def test_reverse_and_ordinary_gears_are_untouched():
    assert gears([-1, -1, 0, 0, 0, 0, 0, 0, 1, 2]) == [-1, -1, 0, 0, 0, 0, 0, 0, 1, 2]
