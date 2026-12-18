"""An independent check of what the recorder wrote: every file matches its schema, session.json lists
exactly the lap files on disk, and each lap's samples are consistent. Returns problems as text."""

from __future__ import annotations

import json
from pathlib import Path

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schema"


def validators() -> dict:
    import jsonschema

    out = {}
    for name in ("lap", "session"):
        schema = json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))
        out[name] = jsonschema.validators.validator_for(schema)(schema)
    return out


def problems(root: Path) -> list[str]:
    found: list[str] = []
    v = validators()
    seen: set[str] = set()
    for session_path in sorted(Path(root).rglob("session.json")):
        session = json.loads(session_path.read_text(encoding="utf-8"))
        errors = [e.message for e in v["session"].iter_errors(session)]
        if errors:
            found.append(f"{session_path}: schema: {errors[0]}")
            continue
        folder = session_path.parent
        on_disk = sorted(p.name for p in folder.glob("lap_*.json"))
        listed = sorted(e["file"] for e in session["laps"])
        if on_disk != listed:
            found.append(f"{folder}: session.json lists {listed} but the folder has {on_disk}")
        entries = {e["file"]: e for e in session["laps"]}
        for name in on_disk:
            doc = json.loads((folder / name).read_text(encoding="utf-8"))
            errors = [e.message for e in v["lap"].iter_errors(doc)]
            if errors:
                found.append(f"{name}: schema: {errors[0]}")
                continue
            lap, rows = doc["lap"], doc["samples"]
            if doc["session"] != session["session"]:
                found.append(f"{name}: session block differs from session.json")
            if lap["lap_id"] in seen:
                found.append(f"{name}: duplicate lap_id")
            seen.add(lap["lap_id"])
            entry = entries.get(name)
            if entry and (entry["lap_id"], entry["lap_time_ms"]) != (lap["lap_id"], lap["lap_time_ms"]):
                found.append(f"{name}: does not match its entry in session.json")
            if lap["sample_count"] != len(rows) or any(len(r) != len(doc["columns"]) for r in rows):
                found.append(f"{name}: sample_count or row length is wrong")
                continue
            elapsed = [r[0] for r in rows]
            if elapsed != sorted(elapsed):
                found.append(f"{name}: elapsed_ms goes backwards")
            if abs(lap["lap_time_ms"] - elapsed[-1]) > 1000:
                found.append(f"{name}: last sample at {elapsed[-1]} ms, lap time {lap['lap_time_ms']} ms")
    return found
