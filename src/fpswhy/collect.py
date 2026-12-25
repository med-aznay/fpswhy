"""Reads the hardware. It never touches the game process, so anti-cheat has nothing to flag."""

from __future__ import annotations

import shutil
import subprocess
import time
from collections.abc import Iterator

import psutil

from .session import Sample

_FIELDS = (
    "utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,"
    "enforced.power.limit,power.max_limit,clocks.gr,{reasons},name"
)
# The field was renamed in newer drivers, so try the current name first.
_REASON_FIELDS = ("clocks_event_reasons.active", "clocks_throttle_reasons.active")


class CollectorError(RuntimeError):
    """The hardware could not be read."""


def parse_gpu_line(line: str) -> dict[str, object]:
    """Turn one line of nvidia-smi CSV output into Sample fields."""
    parts = [part.strip() for part in line.strip().split(",", 9)]
    if len(parts) != 10:
        raise CollectorError(f"Unexpected nvidia-smi output: {line.strip()!r}")
    names = (
        "gpu_util", "vram_used", "vram_total", "gpu_temp",
        "gpu_power", "power_limit", "power_max", "gpu_clock",
    )
    result: dict[str, object] = {name: _number(text) for name, text in zip(names, parts)}
    try:
        result["limit_reasons"] = int(parts[8], 16)
    except ValueError:
        result["limit_reasons"] = 0
    result["gpu_name"] = parts[9]
    return result


def _number(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:  # "[N/A]", "[Not Supported]"
        return None


class GpuReader:
    def __init__(self, gpu_index: int = 0):
        executable = shutil.which("nvidia-smi")
        if executable is None:
            raise CollectorError("nvidia-smi was not found. fpswhy needs an NVIDIA card and driver.")
        self._command = [executable, "-i", str(gpu_index), "--format=csv,noheader,nounits"]
        self._query = ""
        error = ""
        for reasons in _REASON_FIELDS:
            query = "--query-gpu=" + _FIELDS.format(reasons=reasons)
            result = self._run(query)
            if result.returncode == 0:
                self._query = query
                return
            error = (result.stderr or result.stdout).strip()
        raise CollectorError(f"nvidia-smi could not read GPU {gpu_index}: {error}")

    def _run(self, query: str) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                [*self._command, query],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise CollectorError(f"nvidia-smi failed: {error}") from error

    def read(self) -> dict[str, object]:
        result = self._run(self._query)
        if result.returncode != 0:
            raise CollectorError(f"nvidia-smi failed: {(result.stderr or result.stdout).strip()}")
        return parse_gpu_line(result.stdout)


def record(duration: float, interval: float = 1.0, gpu_index: int = 0) -> Iterator[Sample]:
    """Yield samples until `duration` seconds have passed."""
    gpu = GpuReader(gpu_index)
    psutil.cpu_percent(percpu=True)  # the first call only sets the starting point
    start = time.monotonic()
    tick = 1
    while tick * interval <= duration + 1e-9:
        time.sleep(max(0.0, start + tick * interval - time.monotonic()))
        cores = psutil.cpu_percent(percpu=True)
        battery = psutil.sensors_battery()
        yield Sample(
            seconds=round(time.monotonic() - start, 2),
            cpu_util=round(sum(cores) / len(cores), 1),
            cpu_max_core=max(cores),
            ram_util=psutil.virtual_memory().percent,
            on_battery=None if battery is None else battery.power_plugged is False,
            **gpu.read(),
        )
        # Skip ticks we were too slow for, rather than bunching readings together.
        tick = max(tick + 1, int((time.monotonic() - start) / interval) + 1)
