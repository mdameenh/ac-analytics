"""The ideal-lap maths of the dashboard (site/ideal.js), run with node. Skipped where node is missing."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run(expression: str):
    script = f"const I = require({json.dumps(str(ROOT / 'site' / 'ideal.js'))}); console.log(JSON.stringify({expression}));"
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True, timeout=30)
    return json.loads(out.stdout)


LAPS = """[
  {lap_id:"a", lap_time_ms: 113000, sector_times_ms:[35000, 45000, 33000]},
  {lap_id:"b", lap_time_ms: 113500, sector_times_ms:[34500, 46000, 33000]},
  {lap_id:"c", lap_time_ms: 114000, sector_times_ms:[36000, 45500, 32500]},
  {lap_id:"d", lap_time_ms: 99000,  sector_times_ms:[20000, 20000, null]},
  {lap_id:"e", lap_time_ms: 99000,  sector_times_ms:[99000, 99000, 99000]},
  {lap_id:"f", lap_time_ms: 99000,  sector_times_ms:null}
]"""


def test_ideal_lap_takes_the_best_of_each_sector_from_trusted_laps_only():
    got = run(f"I.computeIdeal({LAPS})")
    assert got["best"] == [34500, 45000, 32500]
    assert [lap["lap_id"] for lap in got["from"]] == ["b", "a", "c"]
    assert got["total"] == 112000 and got["count"] == 3
    assert got["bestLap"]["lap_id"] == "a" and got["gainOverBestLap"] == 1000
    assert got["lost"] == [500, 0, 500]


def test_no_trusted_sector_times_means_no_ideal_lap():
    assert run('I.computeIdeal([{lap_time_ms:100000, sector_times_ms:[1,2,3]}, {lap_time_ms:1, sector_times_ms:null}])') is None
    assert run("I.computeIdeal([])") is None


def test_sector_times_that_do_not_add_up_are_not_trusted():
    # cumulative times (35.0, 80.0, 113.0) would add up to far more than the lap time
    assert run("I.usableSectors({lap_time_ms:113000, sector_times_ms:[35000, 80000, 113000]})") is None
    assert run("I.usableSectors({lap_time_ms:113000, sector_times_ms:[35000, 45000, 33100]})") == [35000, 45000, 33100]


@pytest.mark.parametrize("text, ms", [
    ("1:50.250", 110250), ("1:50", 110000), ("1:50,25", 110250), (" 2:03.9 ", 123900), ("0:59.999", 59999),
    ("110.25", None), ("1:60.000", None), ("abc", None), ("", None), ("1:50.2500", None), ("0:00", None),
])
def test_parse_time(text, ms):
    assert run(f"I.parseTime({json.dumps(text)})") == ms


def test_target_is_shared_out_in_the_proportions_of_the_best_sectors_and_adds_up():
    parts = run("I.splitTarget(110000, [34500, 45000, 32500])")
    assert sum(parts) == 110000 and parts[1] > parts[0] > parts[2]
    assert run("I.splitTarget(100001, [1, 1, 1])") == [33334, 33334, 33333]
