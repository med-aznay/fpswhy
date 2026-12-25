"""Collecting, saving, reporting and the command line, all without a graphics card."""

import json
import re

import pytest

from fpswhy import cli
from fpswhy.analyze import analyze
from fpswhy.collect import CollectorError, parse_gpu_line
from fpswhy.report import build_report
from fpswhy.session import Sample, SessionWriter, load_session

# Real output from an RTX 4060 laptop.
REAL_LINE = "2, 1656, 8188, 53, 16.21, 90.00, 140.00, 1890, 0x0000000000000001, NVIDIA GeForce RTX 4060 Laptop GPU\n"


def make_samples(count=20, **changes):
    values = {"gpu_name": "Test GPU", "gpu_util": 97, "limit_reasons": 4, "power_limit": 90, "power_max": 140,
              "gpu_power": 88.5, "on_battery": False, **changes}
    return [Sample(seconds=i, **values) for i in range(1, count + 1)]


def test_parse_real_line():
    values = parse_gpu_line(REAL_LINE)
    assert values["gpu_name"] == "NVIDIA GeForce RTX 4060 Laptop GPU"
    assert (values["gpu_util"], values["power_limit"], values["power_max"]) == (2, 90, 140)
    assert values["limit_reasons"] == 1


def test_parse_unsupported_values():
    values = parse_gpu_line("50, [N/A], 8188, 60, [Not Supported], [N/A], [N/A], 1500, [N/A], Some GPU")
    assert values["gpu_power"] is None
    assert values["limit_reasons"] == 0


def test_parse_garbage():
    with pytest.raises(CollectorError):
        parse_gpu_line("NVIDIA-SMI has failed")


def test_session_round_trip(tmp_path):
    path = tmp_path / "s.csv"
    samples = make_samples(3) + make_samples(1, gpu_power=None, on_battery=None)
    with open(path, "w", newline="", encoding="utf-8") as stream:
        writer = SessionWriter(stream)
        for sample in samples:
            writer.write(sample)
    assert load_session(path) == samples


def test_load_rejects_other_files(tmp_path):
    path = tmp_path / "other.csv"
    path.write_text("a,b\n1,2\n")
    with pytest.raises(ValueError, match="not a fpswhy session"):
        load_session(path)


def test_report_is_complete_and_escaped():
    samples = make_samples(gpu_name="</script><b>GPU")
    html = build_report(samples, analyze(samples))
    assert "<b>GPU" not in html
    assert "[[" not in html
    assert "A low power limit is holding your GPU at 90 W" in html
    data = json.loads(re.search(r'<script id="data"[^>]*>(.*?)</script>', html, re.S).group(1))
    assert len(data["seconds"]) == 20
    assert not re.search(r'(src|href)="https?:', html)


def test_record_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "record", lambda *args: iter(make_samples()))
    assert cli.main(["record", "--out", str(tmp_path)]) == 0
    assert "low power limit" in capsys.readouterr().out
    assert len(list(tmp_path.glob("*.html"))) == 1


def test_driver_failure_keeps_earlier_readings(tmp_path, monkeypatch):
    def broken(*args):
        yield from make_samples()
        raise CollectorError("driver restarted")

    monkeypatch.setattr(cli, "record", broken)
    assert cli.main(["record", "--out", str(tmp_path)]) == 0
    assert len(load_session(next(tmp_path.glob("*.csv")))) == 20


def test_failed_start_leaves_no_file(tmp_path, monkeypatch, capsys):
    def broken(*args):
        raise CollectorError("no NVIDIA card")
        yield

    monkeypatch.setattr(cli, "record", broken)
    assert cli.main(["record", "--out", str(tmp_path)]) == 1
    assert "no NVIDIA card" in capsys.readouterr().err
    assert not list(tmp_path.iterdir())
