from pathlib import Path

import pytest

from fpswhy.analyze import analyze
from fpswhy.session import Sample, load_session

EXAMPLES = Path(__file__).parent.parent / "examples"

HEALTHY = {
    "gpu_util": 90, "vram_used": 4000, "vram_total": 8000, "gpu_temp": 70, "gpu_power": 80,
    "power_limit": 100, "power_max": 140, "gpu_clock": 2000, "limit_reasons": 0,
    "cpu_util": 20, "cpu_max_core": 50, "ram_util": 50, "on_battery": False,
}


def session(count=20, **changes):
    return [Sample(seconds=i, gpu_name="Test GPU", **{**HEALTHY, **changes}) for i in range(1, count + 1)]


def ids(samples):
    return [f.id for f in analyze(samples).findings]


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, ["balanced"]),
        ({"limit_reasons": 0x20}, ["heat"]),
        ({"limit_reasons": 0x20, "gpu_power": 97}, ["heat-target"]),  # hot, but nearly full power
        ({"limit_reasons": 0x40 | 0x08}, ["heat"]),  # not also reported as a power brake
        ({"limit_reasons": 0x80 | 0x08}, ["power-brake"]),
        ({"on_battery": True}, ["battery"]),
        ({"limit_reasons": 0x04}, ["low-power-limit"]),
        ({"limit_reasons": 0x04, "power_limit": 135}, ["power-limit"]),
        ({"vram_used": 7800}, ["vram"]),
        ({"ram_util": 94}, ["ram"]),
        ({"gpu_util": 98}, ["gpu-bound"]),
        ({"gpu_util": 60, "cpu_max_core": 96}, ["cpu"]),
        ({"gpu_util": 60}, ["gpu-spare"]),
    ],
)
def test_each_rule(changes, expected):
    assert ids(session(**changes)) == expected


def test_low_power_limit_quotes_the_numbers():
    finding = analyze(session(limit_reasons=0x04, power_limit=90)).verdict
    assert "90 W" in finding.title
    assert "140 W" in finding.evidence


def test_most_severe_finding_comes_first():
    assert ids(session(gpu_util=98, vram_used=7900, limit_reasons=0x20 | 0x04)) == [
        "heat", "low-power-limit", "vram", "gpu-bound",
    ]


def test_brief_events_are_ignored():
    assert ids(session(count=29) + session(count=1, limit_reasons=0x20 | 0x04, on_battery=True)) == ["balanced"]


def test_idle_session_is_not_diagnosed():
    assert ids(session(count=60, gpu_util=3, limit_reasons=0x01)) == ["no-game"]


def test_menus_and_loading_do_not_dilute_the_result():
    assert ids(session(count=60, gpu_util=5) + session(limit_reasons=0x04)) == ["low-power-limit"]


def test_missing_sensors_do_not_crash():
    missing = dict.fromkeys(
        ["vram_used", "vram_total", "gpu_temp", "gpu_power", "power_limit", "power_max",
         "gpu_clock", "cpu_util", "cpu_max_core", "ram_util", "on_battery"]
    )
    assert ids(session(**missing)) == ["balanced"]
    assert ids(session(**{**missing, "limit_reasons": 0x04 | 0x20})) == ["heat"]
    assert ids(session(gpu_util=None)) == ["no-game"]


@pytest.mark.parametrize(
    ("name", "verdict", "heat"),
    [
        # Real stress tests on one RTX 4060 laptop. All three spent much of the time flagged as
        # hot, but only the first lost real speed (223 test FPS against 249 in the other two).
        ("rtx4060-throttled", "heat", "heat"),
        ("rtx4060-balanced", "low-power-limit", "heat-target"),
        ("rtx4060-extreme", "low-power-limit", "heat-target"),
    ],
)
def test_real_recordings(name, verdict, heat):
    analysis = analyze(load_session(Path(__file__).parent / "data" / f"{name}.csv"))
    assert analysis.verdict.id == verdict
    assert heat in [f.id for f in analysis.findings]


@pytest.mark.parametrize(
    ("name", "expected"),
    [("low-power-limit", "low-power-limit"), ("overheating", "heat"), ("cpu-limited", "cpu")],
)
def test_example_sessions(name, expected):
    assert analyze(load_session(EXAMPLES / f"{name}.csv")).verdict.id == expected
