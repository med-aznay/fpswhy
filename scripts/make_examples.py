"""Writes the SIMULATED sessions in examples/. Run: python scripts/make_examples.py"""

import random
from pathlib import Path

from fpswhy.session import Sample, SessionWriter

BASE = {
    "gpu_util": 97, "vram_used": 5600, "vram_total": 8188, "gpu_temp": 72, "gpu_power": 88,
    "power_limit": 90, "power_max": 140, "gpu_clock": 2100, "limit_reasons": 0,
    "cpu_util": 24, "cpu_max_core": 58, "ram_util": 61,
}
SCENARIOS = {
    "low-power-limit": {"limit_reasons": 0x04},
    "overheating": {"limit_reasons": 0x20, "gpu_temp": 87, "gpu_clock": 1500, "gpu_power": 70},
    "cpu-limited": {"gpu_util": 58, "cpu_max_core": 95, "cpu_util": 41, "gpu_power": 55, "gpu_temp": 63},
}
SPREAD = {"gpu_util": 2, "gpu_temp": 1, "gpu_power": 1.5, "gpu_clock": 35, "vram_used": 60, "cpu_util": 4, "cpu_max_core": 4, "ram_util": 0.5}


def main() -> None:
    folder = Path(__file__).parent.parent / "examples"
    folder.mkdir(exist_ok=True)
    for name, changes in SCENARIOS.items():
        rng = random.Random(name)
        with open(folder / f"{name}.csv", "w", newline="", encoding="utf-8") as stream:
            writer = SessionWriter(stream)
            for second in range(1, 121):
                values = {**BASE, **changes}
                for key, spread in SPREAD.items():
                    values[key] = round(values[key] + rng.gauss(0, spread), 1)
                    if key in ("gpu_util", "cpu_max_core"):
                        values[key] = min(100, values[key])
                writer.write(Sample(seconds=second, gpu_name="Simulated GPU (example data)", on_battery=False, **values))


if __name__ == "__main__":
    main()
