"""Command line: `fpswhy record` and `fpswhy report`."""

from __future__ import annotations

import argparse
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

from .analyze import Analysis, analyze
from .collect import CollectorError, record
from .report import write_report
from .session import SessionWriter, load_session


def _positive(text: str) -> float:
    value = float(text)
    if not 0 < value < float("inf"):
        raise argparse.ArgumentTypeError("must be greater than 0")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fpswhy", description="Find out what is holding back your frame rate.")
    commands = parser.add_subparsers(dest="command", required=True)

    rec = commands.add_parser("record", help="record while you play, then create a report")
    rec.add_argument("--seconds", type=_positive, default=120, help="how long to record (default: 120)")
    rec.add_argument("--interval", type=_positive, default=1, help="seconds between readings (default: 1)")
    rec.add_argument("--gpu", type=int, default=0, help="GPU number from nvidia-smi (default: 0)")
    rec.add_argument("--out", type=Path, default=Path("sessions"), help="folder for results (default: sessions)")
    rec.add_argument("--open", action="store_true", help="open the report when done")

    rep = commands.add_parser("report", help="create a report from a recorded session")
    rep.add_argument("session", type=Path, help="CSV file made by 'fpswhy record'")
    rep.add_argument("--open", action="store_true", help="open the report when done")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles may not default to UTF-8
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    try:
        path = _record(args) if args.command == "record" else args.session
        return _report(path, args.open)
    except (CollectorError, OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


def _record(args: argparse.Namespace) -> Path:
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"{datetime.now():%Y-%m-%d_%H-%M-%S}.csv"
    print(f"Recording for {args.seconds:g} seconds. Play normally; press Ctrl+C to stop early.")
    count = 0
    problem = "Nothing was recorded."
    with open(path, "w", newline="", encoding="utf-8") as stream:
        writer = SessionWriter(stream)
        try:
            for sample in record(args.seconds, args.interval, args.gpu):
                writer.write(sample)
                count += 1
        except KeyboardInterrupt:
            print("Stopped early.")
        except CollectorError as error:
            problem = str(error)
            if count:
                # Keep what we have: the driver can restart in the middle of a session.
                print(f"Recording ended early: {error}", file=sys.stderr)
    if not count:
        path.unlink()
        raise CollectorError(problem)
    return path


def _report(session: Path, open_it: bool) -> int:
    samples = load_session(session)
    if not samples:
        raise ValueError(f"{session} has no readings")
    analysis = analyze(samples)
    path = session.with_suffix(".html")
    write_report(path, samples, analysis)
    _print_findings(analysis)
    print(f"\nReport: {path.resolve()}")
    if open_it:
        webbrowser.open(path.resolve().as_uri())
    return 0


def _print_findings(analysis: Analysis) -> None:
    for finding in analysis.findings:
        print(f"\n[{finding.severity.upper()}] {finding.title}\n  {finding.evidence}")
        for fix in finding.fixes:
            print(f"  - {fix}")
