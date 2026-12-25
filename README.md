# fpswhy

**Find out what is holding back your frame rate, with evidence.**

fpswhy records your hardware while you play, then explains in plain English what limited
performance: heat, a low power limit, full memory, the CPU, or nothing at all.

It is not an "FPS booster". It changes no settings and never touches the game.

![A fpswhy report. The headline reads: A low power limit is holding your GPU at 90 W.](docs/report.png)

*A report made from simulated example data.*

## Quick start

You need Windows or Linux, Python 3.10+ and an NVIDIA graphics card. It has only been tried on
real hardware on Windows 11 so far.

Download this project, open a terminal in its folder, then run:

```
pip install .
fpswhy record --seconds 120 --open
```

Start your game first, run the command, then play normally. You get a CSV with every reading and
an HTML report that works offline.

No NVIDIA card? Try it on the included **simulated** data:

```
fpswhy report examples/low-power-limit.csv --open
```

## Case study: a "slow" gaming laptop

An RTX 4060 laptop was stress tested three times with the same load. The numbers are frame rates
in a synthetic test scene, not in a game.

| Run | GPU only | GPU + CPU | What fpswhy said |
|---|---|---|---|
| Extreme Performance mode, first run | 223 | 187 | Heat is slowing your GPU down |
| Balanced mode | 249 | 227 | A low power limit is holding your GPU |
| Extreme Performance mode, repeated | 249 | 226 | A low power limit is holding your GPU |

The performance mode made no measurable difference, but heat did. The first run started warmer,
and GPU power fell from about 89 W to 50 W while the temperature stayed near 75 °C.

These recordings also exposed a flaw in fpswhy. It used to report any frequent thermal flag as a
serious problem, even when the GPU was losing almost nothing. It now checks how much allowed power
went unused, and all three recordings are part of the test suite.

## What it looks for

| Finding | How it is detected |
|---|---|
| Overheating | The NVIDIA driver reports a thermal slowdown in 10% or more of play time, and the GPU leaves 10% or more of its allowed power unused while hot. A smaller gap is only a note |
| Playing on battery | The PC was unplugged for 10% or more of play time |
| Hardware slowdown | The driver reports a hardware or power brake slowdown that heat does not explain |
| Low power limit | The GPU was held at its power limit, and that limit is under 85% of the card's maximum |
| Full video memory | 95% or more in use for at least 20% of play time |
| Full system memory | 90% or more in use for at least 20% of play time |
| CPU limit | The GPU was typically under 85% busy while one CPU core was at 85% or more |

Readings where the GPU is under 20% busy are treated as menus or loading and left out. All the
thresholds are named constants at the top of [`analyze.py`](src/fpswhy/analyze.py).

## Limitations

- **It does not measure FPS.** Use your game's counter or a tool like PresentMon alongside it.
- **Findings are likely explanations, not proof.** Change one thing at a time and record again.
- **CPU limits can be missed.** Windows moves game threads between cores, which can hide a busy one.
- **NVIDIA only.** Data comes from `nvidia-smi`, so AMD and Intel cards are not supported.
- **The reported maximum power may not be reachable** on some laptops.

## How it works

| File | Job |
|---|---|
| `collect.py` | Reads `nvidia-smi` and `psutil` once a second |
| `session.py` | Saves each reading to CSV immediately, so a crash loses nothing |
| `analyze.py` | One small function per rule, each returning a finding with its evidence |
| `report.py` | Builds the self-contained HTML report |

## Development

```
pip install -e ".[dev]"
pytest
```

The tests need no graphics card.

## License

MIT
