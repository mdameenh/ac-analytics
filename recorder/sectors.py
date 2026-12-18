"""Sector times of a lap, from the game's sector index and last-sector time.

The game normally advances the sector index 0 -> 1 -> 2 and, a tick later, updates its last-sector
time to the sector just finished; the last sector's time is read when the lap ends. Some tracks
(seen on a modded Abu Dhabi) jump the index 0 -> 2 and never report the middle sector at all. The
three sectors still add up to the lap time, so ONE missing sector is the lap time minus the others.
That is a calculation, not a reading, and it is only made when exactly one is missing.

Used by the lap detector (while recording) and by the index builder (to complete older files).
"""

from __future__ import annotations

from typing import Optional, Sequence

LOOKAHEAD_SAMPLES = 4  # the game updates its last-sector time a tick or so after the index moves


def sector_times(
    rows: Sequence[tuple[Optional[int], Optional[int]]],
    final: Optional[int],
    lap_time: Optional[int],
) -> list[Optional[int]]:
    """One entry per sector of the lap: ``rows`` are (sector_index, last_sector_time) per sample,
    ``final`` is the reading of the last sector's time at the end of the lap (None if unreliable)."""
    indexes = [i for i, _ in rows if i is not None]
    if not indexes:
        return [final] if final is not None else []
    count = max(indexes) + 1
    slots: list[Optional[int]] = [None] * count

    for n in range(1, len(rows)):
        before, after = rows[n - 1][0], rows[n][0]
        if before is None or after is None or after <= before or before >= count:
            continue
        previous = rows[n - 1][1]
        for j in range(n, min(n + LOOKAHEAD_SAMPLES, len(rows))):
            candidate = rows[j][1]
            if candidate is not None and candidate != previous:
                slots[before] = candidate  # sector `before` has just been completed
                break

    last = indexes[-1]
    if final is not None and last < count and slots[last] is None:
        slots[last] = final

    missing = [i for i, v in enumerate(slots) if v is None]
    if len(missing) == 1 and count > 1 and lap_time is not None and lap_time > 0:
        rest = lap_time - sum(v for v in slots if v is not None)
        if rest > 0:
            slots[missing[0]] = rest
    return slots
