"""R-02: turn a shared-memory snapshot into a telemetry sample."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from recorder.ac_shared_memory import AcPages
from recorder.channels import ELAPSED_MS, Channel

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Sample:
    values: dict[str, Any]  # channel name -> value or None; deterministic key order


class TelemetrySampler:
    def __init__(self, channels: Iterable[Channel]) -> None:
        self._channels = tuple(channels)
        self._failed: set[str] = set()

    @property
    def channel_names(self) -> list[str]:
        return [ELAPSED_MS] + [ch.name for ch in self._channels]

    def sample(self, pages: AcPages, elapsed_ms: float) -> Sample:
        values: dict[str, Any] = {ELAPSED_MS: int(round(elapsed_ms))}
        for ch in self._channels:
            try:
                values[ch.name] = ch.getter(pages)
            except Exception:  # one broken channel must never stop recording
                values[ch.name] = None
                if ch.name not in self._failed:
                    self._failed.add(ch.name)
                    log.exception("channel %s failed; recording it as null", ch.name)
        return Sample(values)
