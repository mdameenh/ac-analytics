#!/usr/bin/env python3
"""Validate the practice lap files under data/ and write index.json (what the dashboard loads).

    python scripts/build_index.py

Exit code 0 = ready to publish, 1 = at least one file is wrong (each problem is printed with its path).

Checks: strict JSON, the recorder's JSON Schemas (schema/), schema_version 1, session/lap consistency,
unique session and lap ids, sample count and row widths, required channels, and a size limit.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from recorder.lapindex import BuildError, build as build_index_of  # noqa: E402  (shared with the local dashboard)

DATA = ROOT / "data"
SCHEMA = ROOT / "schema"
INDEX = ROOT / "index.json"


def make_validators(schema_dir: Path) -> dict:
    import jsonschema  # a dependency of the build only (requirements.txt)

    validators = {}
    for name in ("session", "lap"):
        schema = json.loads((schema_dir / f"{name}.schema.json").read_text(encoding="utf-8"))
        cls = jsonschema.validators.validator_for(schema)
        cls.check_schema(schema)
        validators[name] = cls(schema)
    return validators


def check_schema(validator, doc, path: Path) -> None:
    errors = sorted(validator.iter_errors(doc), key=lambda e: list(e.absolute_path))
    if errors:
        e = errors[0]
        where = "/".join(str(p) for p in e.absolute_path) or "(root)"
        more = f" (+{len(errors) - 1} more)" if len(errors) > 1 else ""
        raise BuildError(f"{path.relative_to(ROOT)}: schema: {where}: {e.message[:160]}{more}")


def build() -> dict:
    validators = make_validators(SCHEMA)

    def validate(kind: str, doc, path: Path) -> None:
        check_schema(validators[kind], doc, path)

    return build_index_of(DATA, prefix="data", validate=validate)


def main() -> int:
    try:
        index = build()
    except BuildError as exc:
        print(f"BUILD FAILED: {exc}", file=sys.stderr)
        return 1
    INDEX.write_text(json.dumps(index, separators=(",", ":"), ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Indexed {len(index['sessions'])} practice session(s) and {len(index['laps'])} lap(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
