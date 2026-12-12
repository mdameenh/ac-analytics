"""Tests for scripts/build_index.py.

They run on a small fixed copy of a session (tests/fixtures/), never on the real data/ folder, so adding
laps to data/ cannot make them fail. Bad real data is caught by the build step itself.
"""

import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_index  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "data"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A scratch repository root: the fixture data and the real schemas. Safe to break."""
    shutil.copytree(FIXTURE, tmp_path / "data")
    shutil.copytree(ROOT / "schema", tmp_path / "schema")
    monkeypatch.setattr(build_index, "ROOT", tmp_path)
    monkeypatch.setattr(build_index, "DATA", tmp_path / "data")
    monkeypatch.setattr(build_index, "SCHEMA", tmp_path / "schema")
    monkeypatch.setattr(build_index, "INDEX", tmp_path / "index.json")
    return tmp_path


def lap_files(repo):
    return sorted((repo / "data").glob("practice/**/lap_*.json"))


def edit(path, change):
    doc = json.loads(path.read_text(encoding="utf-8"))
    change(doc)
    path.write_text(json.dumps(doc), encoding="utf-8")


def test_fixture_builds(repo):
    index = build_index.build()
    assert len(index["sessions"]) == 1 and len(index["laps"]) == 3
    assert index["sessions"][0]["track"] == "spa"
    assert index["sessions"][0]["best_lap_ms"] == 123942
    assert sorted(x["lap_time_ms"] for x in index["laps"]) == [123942, 125652, 135371]
    assert all(x["top_speed_kmh"] > 200 for x in index["laps"])
    assert all(0 < x["avg_speed_kmh"] < x["top_speed_kmh"] for x in index["laps"])
    assert all(x["file"].startswith("data/practice/") for x in index["laps"])


def test_an_empty_data_folder_builds_an_empty_index(repo):
    shutil.rmtree(repo / "data" / "practice")
    index = build_index.build()
    assert index["sessions"] == [] and index["laps"] == []


def test_other_session_types_are_not_indexed(repo):
    (repo / "data" / "race").mkdir()
    shutil.copytree(repo / "data" / "practice", repo / "data" / "race" / "copy")
    assert len(build_index.build()["laps"]) == 3  # only data/practice/ is read


def test_main_writes_index_json(repo):
    assert build_index.main() == 0
    written = json.loads((repo / "index.json").read_text(encoding="utf-8"))
    assert len(written["laps"]) == 3


def test_main_returns_1_and_names_the_file_on_error(repo, capsys):
    lap_files(repo)[0].write_text("{not json", encoding="utf-8")
    assert build_index.main() == 1
    assert "lap_001.json" in capsys.readouterr().err
    assert not (repo / "index.json").exists()


def test_sample_count_mismatch_fails(repo):
    edit(lap_files(repo)[0], lambda d: d["lap"].update(sample_count=d["lap"]["sample_count"] + 1))
    with pytest.raises(build_index.BuildError, match="sample_count"):
        build_index.build()


def test_wrong_row_width_fails(repo):
    edit(lap_files(repo)[0], lambda d: d["samples"][5].pop())
    with pytest.raises(build_index.BuildError):
        build_index.build()


def test_unsupported_schema_version_fails(repo):
    edit(lap_files(repo)[0], lambda d: d.update(schema_version=2))
    with pytest.raises(build_index.BuildError, match="schema_version"):
        build_index.build()


def test_missing_required_channel_fails(repo):
    def drop(doc):
        i = doc["columns"].index("speed_kmh")
        doc["columns"].pop(i)
        for row in doc["samples"]:
            row.pop(i)

    edit(lap_files(repo)[0], drop)
    with pytest.raises(build_index.BuildError):
        build_index.build()


def test_duplicate_session_id_fails(repo):
    session_dir = lap_files(repo)[0].parent
    shutil.copytree(session_dir, session_dir.parent / "session_copy")
    with pytest.raises(build_index.BuildError, match="duplicate"):
        build_index.build()


def test_invalid_json_fails(repo):
    lap_files(repo)[0].write_text("{not json", encoding="utf-8")
    with pytest.raises(build_index.BuildError, match="invalid JSON"):
        build_index.build()


def test_non_standard_json_constants_fail(repo):
    path = lap_files(repo)[0]
    path.write_text(path.read_text(encoding="utf-8").replace('"samples"', '"x":NaN,"samples"', 1), encoding="utf-8")
    with pytest.raises(build_index.BuildError):
        build_index.build()
