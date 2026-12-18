"""Build index.json (what the dashboard loads) from a folder of recorded practice sessions.

Used twice: by ``scripts/build_index.py`` (strict: any wrong file fails the build, files are checked
against the JSON Schemas) and by the local dashboard server (lenient: a file that cannot be used is
skipped and reported, so one bad file never hides the other laps).

Only ``<data_dir>/practice/**/session.json`` and the ``lap_*.json`` files beside it are read. File
names in the index start with ``prefix`` (``data``): that is the URL under which the folder is served.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from recorder.sectors import sector_times

SUPPORTED_SCHEMA_VERSIONS = {1}
MAX_FILE_BYTES = 10 * 1024 * 1024
REQUIRED_CHANNELS = ("elapsed_ms", "distance_m", "speed_kmh")

# validate(kind, document, path): raise BuildError when the document breaks its JSON Schema.
Validate = Callable[[str, Any, Path], None]


class BuildError(Exception):
    """A data file that must be fixed before publishing."""


def _reject_constant(name: str):
    raise ValueError(f"non-standard JSON constant {name}")


class _Names:
    def __init__(self, data_dir: Path, prefix: str) -> None:
        self.data_dir, self.prefix = data_dir, prefix

    def rel(self, path: Path) -> str:
        return f"{self.prefix}/{path.relative_to(self.data_dir).as_posix()}"


def load(path: Path, names: _Names):
    if path.stat().st_size > MAX_FILE_BYTES:
        raise BuildError(f"{names.rel(path)}: larger than {MAX_FILE_BYTES // 1024 // 1024} MB")
    try:
        return json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)
    except (OSError, ValueError) as exc:
        raise BuildError(f"{names.rel(path)}: invalid JSON: {exc}") from exc


def check_version(doc, rel: str) -> None:
    version = doc.get("schema_version") if isinstance(doc, dict) else None
    if version not in SUPPORTED_SCHEMA_VERSIONS:
        raise BuildError(f"{rel}: unsupported schema_version {version!r}")


def completed_sectors(lap: dict, columns: list, samples: list) -> Optional[list]:
    """The stored sector times, completed from the lap's own samples when the file holds fewer than
    three (laps recorded before the recorder could cope with a track whose game skips a sector).
    Returns the stored value unchanged when nothing can be improved."""
    stored = lap.get("sector_times_ms")
    if isinstance(stored, list) and len(stored) >= 3 and None not in stored:
        return stored
    if "sector_index" not in columns or "last_sector_time_ms" not in columns:
        return stored
    si, ti = columns.index("sector_index"), columns.index("last_sector_time_ms")
    rows = [(r[si], r[ti]) for r in samples]
    final = stored[-1] if isinstance(stored, list) and stored else None
    try:
        rebuilt = sector_times(rows, final, lap.get("lap_time_ms"))
    except TypeError:  # a malformed value somewhere: keep what the file says
        return stored
    return rebuilt if len(rebuilt) == 3 and None not in rebuilt else stored


def lap_entry(lap_file: Path, session: dict, names: _Names, validate: Optional[Validate]) -> dict:
    rel = names.rel(lap_file)
    doc = load(lap_file, names)
    check_version(doc, rel)
    if validate:
        validate("lap", doc, lap_file)

    try:
        lap, columns, samples = doc["lap"], doc["columns"], doc["samples"]
        if doc["session"].get("session_id") != session["session_id"] or doc["session"].get("type") != "practice":
            raise BuildError(f"{rel}: session metadata does not match session.json")
        if lap["sample_count"] != len(samples) or len(samples) < 2:
            raise BuildError(f"{rel}: sample_count does not match the samples")
        if any(len(row) != len(columns) for row in samples):
            raise BuildError(f"{rel}: a sample row is not as wide as columns")
        missing = [c for c in REQUIRED_CHANNELS if c not in columns]
        if missing:
            raise BuildError(f"{rel}: missing required channels {missing}")
        if not isinstance(lap["lap_time_ms"], (int, float)) or lap["lap_time_ms"] <= 0:
            raise BuildError(f"{rel}: invalid lap_time_ms")

        speed = columns.index("speed_kmh")
        speeds = [row[speed] for row in samples if isinstance(row[speed], (int, float))]
        return {
            "lap_id": lap["lap_id"],
            "file": rel,
            "number": lap.get("number"),
            "run": lap.get("run"),
            "lap_time_ms": lap["lap_time_ms"],
            "sector_times_ms": completed_sectors(lap, columns, samples),
            "sample_count": len(samples),
            "completed_at": lap.get("completed_at"),
            "top_speed_kmh": round(max(speeds), 1) if speeds else None,
            # mean of the samples; they are evenly spaced in time, so this is the time-weighted average
            "avg_speed_kmh": round(sum(speeds) / len(speeds), 1) if speeds else None,
            "validity": lap.get("validity", {}),
            "session_id": session["session_id"],
            "track": session["track"],
            "layout": session.get("layout"),
            "car": session["car"],
            "date": (session.get("started_at") or "")[:10],
        }
    except (KeyError, TypeError, AttributeError) as exc:  # only reachable without a schema check
        raise BuildError(f"{rel}: malformed lap file ({type(exc).__name__}: {exc})") from exc


def build(
    data_dir: Path,
    *,
    prefix: str = "data",
    validate: Optional[Validate] = None,
    problems: Optional[list[str]] = None,
) -> dict:
    """The index of ``data_dir``. With ``problems`` (a list) the build is lenient: unusable files are
    skipped and described there; without it the first problem raises BuildError."""
    data_dir = Path(data_dir)
    names = _Names(data_dir, prefix)
    sessions, laps = [], []
    session_ids: set[str] = set()
    lap_ids: set[str] = set()

    def fail(exc: BuildError) -> None:
        if problems is None:
            raise exc
        problems.append(str(exc))

    for session_file in sorted(data_dir.glob("practice/**/session.json")):
        rel = names.rel(session_file)
        try:
            doc = load(session_file, names)
            check_version(doc, rel)
            if validate:
                validate("session", doc, session_file)
            try:
                session = doc["session"]
                session_id, session_type = session["session_id"], session["type"]
                session["track"], session["car"], session["started_at"]
            except (KeyError, TypeError) as exc:
                raise BuildError(f"{rel}: malformed session file ({type(exc).__name__}: {exc})") from exc
            if session_id in session_ids:
                raise BuildError(f"{rel}: duplicate session_id {session_id}")
            if session_type != "practice":
                raise BuildError(f"{rel}: under practice/ but type is {session_type!r}")
        except BuildError as exc:
            fail(exc)
            continue
        session_ids.add(session_id)

        session_laps = []
        for lap_file in sorted(session_file.parent.glob("lap_*.json")):
            try:
                entry = lap_entry(lap_file, session, names, validate)
                if entry["lap_id"] in lap_ids:
                    raise BuildError(f"{names.rel(lap_file)}: duplicate lap_id {entry['lap_id']}")
            except BuildError as exc:
                fail(exc)
                continue
            lap_ids.add(entry["lap_id"])
            session_laps.append(entry)

        sessions.append({
            "session_id": session_id, "type": "practice", "track": session["track"],
            "layout": session.get("layout"), "car": session["car"], "started_at": session["started_at"],
            "file": rel, "lap_count": len(session_laps),
            "best_lap_ms": min((x["lap_time_ms"] for x in session_laps), default=None),
            "laps": session_laps,
        })
        laps.extend(session_laps)

    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "sessions": sessions,
        "laps": laps,
    }
