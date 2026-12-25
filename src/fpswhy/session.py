"""The recorded data: one Sample per reading, stored as a plain CSV file."""

from __future__ import annotations

import csv
from dataclasses import dataclass, fields
from pathlib import Path
from typing import IO


@dataclass(frozen=True)
class Sample:
    """One reading. A value the hardware did not report is None, never 0."""

    seconds: float
    gpu_name: str
    gpu_util: float | None = None  # percent
    vram_used: float | None = None  # MiB
    vram_total: float | None = None  # MiB
    gpu_temp: float | None = None  # Celsius
    gpu_power: float | None = None  # watts
    power_limit: float | None = None  # watts, the limit in force right now
    power_max: float | None = None  # watts, the highest limit the card reports
    gpu_clock: float | None = None  # MHz
    limit_reasons: int = 0  # NVIDIA bitmask, see analyze.py
    cpu_util: float | None = None  # percent, all cores
    cpu_max_core: float | None = None  # percent, busiest logical core
    ram_util: float | None = None  # percent
    on_battery: bool | None = None


COLUMNS = [f.name for f in fields(Sample)]


class SessionWriter:
    """Writes each sample straight to disk, so a crash cannot lose the session."""

    def __init__(self, stream: IO[str]):
        self._stream = stream
        self._csv = csv.writer(stream)
        self._csv.writerow(COLUMNS)

    def write(self, sample: Sample) -> None:
        values = (getattr(sample, name) for name in COLUMNS)
        self._csv.writerow(["" if v is None else v for v in values])
        self._stream.flush()


def load_session(path: Path) -> list[Sample]:
    with open(path, newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        missing = set(COLUMNS) - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path} is not a fpswhy session (missing: {', '.join(sorted(missing))})")
        try:
            return [_parse_row(row) for row in reader]
        except (TypeError, ValueError) as error:
            raise ValueError(f"{path}, line {reader.line_num}: {error}") from error


def _parse_row(row: dict[str, str]) -> Sample:
    values: dict[str, object] = {}
    for name in COLUMNS:
        text = row[name]
        if name == "gpu_name":
            values[name] = text
        elif name == "limit_reasons":
            values[name] = int(text or 0)
        elif name == "on_battery":
            values[name] = None if text == "" else text == "True"
        else:
            values[name] = None if text == "" else float(text)
    return Sample(**values)
