"""Turns a session into findings.

Each rule looks at one possible limit and returns a Finding with the numbers behind it,
or None. The thresholds are judgement calls, so they are all named here in one place.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from statistics import median

from .session import Sample

# Bits from NVIDIA's "clocks event reasons" mask (nvml.h).
SW_POWER_CAP = 0x04
HW_SLOWDOWN = 0x08
SW_THERMAL = 0x20
HW_THERMAL = 0x40
HW_POWER_BRAKE = 0x80
THERMAL = SW_THERMAL | HW_THERMAL

ACTIVE_GPU_UTIL = 20  # percent; below this we assume no game is rendering
MIN_ACTIVE_SAMPLES = 10
THERMAL_SHARE = 0.10  # share of play time slowed by heat before we report it
HEAT_POWER_GAP = 0.10  # allowed power left unused while hot
BATTERY_SHARE = 0.10
POWER_SHARE = 0.30
LOW_LIMIT_RATIO = 0.85  # power limit / card maximum
VRAM_FULL = 0.95
VRAM_SHARE = 0.20
RAM_FULL = 90  # percent
RAM_SHARE = 0.20
GPU_BUSY = 95  # percent
GPU_SPARE = 85  # percent
CORE_BUSY = 85  # percent

SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2, "good": 3}


@dataclass(frozen=True)
class Finding:
    id: str
    severity: str  # one of SEVERITY_ORDER
    title: str
    evidence: str
    fixes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Analysis:
    findings: list[Finding]
    active: list[Sample]

    @property
    def verdict(self) -> Finding:
        return self.findings[0]


def analyze(samples: list[Sample]) -> Analysis:
    active = [s for s in samples if s.gpu_util is not None and s.gpu_util >= ACTIVE_GPU_UTIL]
    if len(active) < MIN_ACTIVE_SAMPLES:
        finding = Finding(
            "no-game",
            "info",
            "No game detected",
            f"The GPU was at least {ACTIVE_GPU_UTIL}% busy in only {len(active)} of "
            f"{len(samples)} readings. At least {MIN_ACTIVE_SAMPLES} are needed.",
            ["Start your game first, then record for at least a minute while you play."],
        )
        return Analysis([finding], active)

    findings = [f for rule in RULES if (f := rule(active)) is not None]
    if not findings:
        findings = [_nothing_found(active)]
    findings.sort(key=lambda f: SEVERITY_ORDER[f.severity])  # stable: rule order breaks ties
    return Analysis(findings, active)


def _values(samples: list[Sample], name: str) -> list[float]:
    return [v for s in samples if (v := getattr(s, name)) is not None]


def _share(samples: list[Sample], test: Callable[[Sample], object]) -> float:
    return sum(1 for s in samples if test(s)) / len(samples)


def check_heat(samples: list[Sample]) -> Finding | None:
    hot = [s for s in samples if s.limit_reasons & THERMAL]
    share = len(hot) / len(samples)
    if share < THERMAL_SHARE:
        return None
    temps = _values(samples, "gpu_temp")
    peak = f" The peak temperature was {max(temps):.0f} °C." if temps else ""
    evidence = f"The driver reported a thermal slowdown in {share:.0%} of play time.{peak}"

    # The driver sets this flag even when it only trims a few MHz to hold its target
    # temperature. Power left unused while hot shows whether heat cost anything real.
    unused = [1 - s.gpu_power / s.power_limit for s in hot if s.gpu_power is not None and s.power_limit]
    if unused:
        gap = max(0.0, median(unused))
        evidence += f" While hot, the GPU typically left {gap:.0%} of its allowed power unused."
        if gap < HEAT_POWER_GAP:
            return Finding(
                "heat-target",
                "info",
                "Your GPU is at its temperature target, but losing little",
                evidence,
                ["Better cooling may help a little, and more in longer sessions."],
            )
    return Finding(
        "heat",
        "critical",
        "Heat is slowing your GPU down",
        evidence,
        [
            "Raise the back of the laptop, or improve case airflow on a desktop.",
            "Clean the fans and vents.",
            "Try a stronger fan profile.",
        ],
    )


def check_battery(samples: list[Sample]) -> Finding | None:
    share = _share(samples, lambda s: s.on_battery)
    if share < BATTERY_SHARE:
        return None
    return Finding(
        "battery",
        "critical",
        "You were playing on battery",
        f"The PC was unplugged for {share:.0%} of play time. Laptops cut GPU power on battery.",
        ["Plug in the charger that came with the laptop. Many USB-C chargers are too weak."],
    )


def check_hardware_brake(samples: list[Sample]) -> Finding | None:
    # HW_SLOWDOWN is also set by thermal slowdowns, which check_heat already covers.
    share = _share(
        samples,
        lambda s: s.limit_reasons & HW_POWER_BRAKE
        or (s.limit_reasons & HW_SLOWDOWN and not s.limit_reasons & THERMAL),
    )
    if share < THERMAL_SHARE:
        return None
    return Finding(
        "power-brake",
        "critical",
        "The hardware is forcing your GPU to slow down",
        f"The driver reported a hardware slowdown not explained by heat in {share:.0%} of play time.",
        ["Check that the original charger or the GPU power cables are firmly connected."],
    )


def check_power_limit(samples: list[Sample]) -> Finding | None:
    share = _share(samples, lambda s: s.limit_reasons & SW_POWER_CAP)
    limits, maximums = _values(samples, "power_limit"), _values(samples, "power_max")
    if share < POWER_SHARE or not limits or not maximums:
        return None
    limit, maximum = median(limits), max(maximums)
    evidence = f"The GPU was held at its power limit in {share:.0%} of play time. "
    if limit < maximum * LOW_LIMIT_RATIO:
        return Finding(
            "low-power-limit",
            "warning",
            f"A low power limit is holding your GPU at {limit:.0f} W",
            evidence + f"The limit was {limit:.0f} W, and the card reports a maximum of {maximum:.0f} W.",
            [
                "Choose the highest performance profile in your laptop maker's app.",
                "Use the original charger.",
                "Some laptops cannot reach the reported maximum, so treat it as a ceiling, not a promise.",
            ],
        )
    return Finding(
        "power-limit",
        "info",
        "Your GPU is using all the power it is allowed",
        evidence + f"The limit was {limit:.0f} W of a possible {maximum:.0f} W, which is normal in heavy games.",
    )


def check_vram(samples: list[Sample]) -> Finding | None:
    known = [s for s in samples if s.vram_used is not None and s.vram_total]
    if not known:
        return None
    share = _share(known, lambda s: s.vram_used / s.vram_total >= VRAM_FULL)
    if share < VRAM_SHARE:
        return None
    peak = max(known, key=lambda s: s.vram_used)
    return Finding(
        "vram",
        "warning",
        "Your video memory is full",
        f"It was at least {VRAM_FULL:.0%} full in {share:.0%} of play time, peaking at "
        f"{peak.vram_used / 1024:.1f} of {peak.vram_total / 1024:.1f} GB. This often causes stutter.",
        ["Lower texture quality first.", "Close browsers and other apps that use the GPU."],
    )


def check_ram(samples: list[Sample]) -> Finding | None:
    known = _values(samples, "ram_util")
    if not known:
        return None
    share = sum(1 for v in known if v >= RAM_FULL) / len(known)
    if share < RAM_SHARE:
        return None
    return Finding(
        "ram",
        "warning",
        "Your system memory is nearly full",
        f"It was at least {RAM_FULL}% full in {share:.0%} of play time, peaking at {max(known):.0f}%.",
        ["Close browsers and background apps before playing."],
    )


def check_gpu_load(samples: list[Sample]) -> Finding | None:
    """Who is waiting for whom? Always says something unless the load is in between."""
    load = median(_values(samples, "gpu_util"))
    cores = _values(samples, "cpu_max_core")
    if load >= GPU_BUSY:
        return Finding(
            "gpu-bound",
            "good",
            "Your GPU is fully used",
            f"It was typically {load:.0f}% busy, so the GPU sets your frame rate.",
            ["For more FPS, lower the resolution or graphics settings, or turn on DLSS."],
        )
    if load >= GPU_SPARE:
        return None
    if cores and median(cores) >= CORE_BUSY:
        return Finding(
            "cpu",
            "warning",
            "Your CPU is probably the limit",
            f"The GPU was typically only {load:.0f}% busy while the busiest CPU core was at "
            f"{median(cores):.0f}%.",
            [
                "Lower CPU-heavy settings: view distance, crowds, physics and shadows.",
                "Close background apps.",
                "Lowering the resolution will not help much here.",
            ],
        )
    return Finding(
        "gpu-spare",
        "info",
        "Your GPU had time to spare",
        f"It was typically only {load:.0f}% busy, and no CPU core was clearly overloaded.",
        [
            "Check for a frame rate cap or V-Sync. If you are already at your cap, this is fine.",
            "A CPU limit is still possible: Windows moves game threads between cores, which can hide it.",
        ],
    )


def _nothing_found(samples: list[Sample]) -> Finding:
    load = median(_values(samples, "gpu_util"))
    return Finding(
        "balanced",
        "good",
        "No single limit stands out",
        f"The GPU was typically {load:.0f}% busy, which is close to fully used.",
    )


RULES: tuple[Callable[[list[Sample]], Finding | None], ...] = (
    check_heat,
    check_battery,
    check_hardware_brake,
    check_power_limit,
    check_vram,
    check_ram,
    check_gpu_load,
)
