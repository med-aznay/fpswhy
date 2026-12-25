"""Builds the report: one HTML file with no outside requests, so it works offline."""

from __future__ import annotations

import json
from html import escape
from pathlib import Path
from statistics import median

from .analyze import Analysis, Finding
from .session import Sample

_ICONS = {"critical": "✕", "warning": "!", "info": "i", "good": "✓"}
_LABELS = {"critical": "Problem", "warning": "Limit", "info": "Note", "good": "Good"}


def write_report(path: Path, samples: list[Sample], analysis: Analysis) -> None:
    path.write_text(build_report(samples, analysis), encoding="utf-8")


def build_report(samples: list[Sample], analysis: Analysis) -> str:
    first, *others = analysis.findings
    charts = _charts(samples)
    # "<" is escaped so no text in the data can close the script tag.
    data = json.dumps({"seconds": [s.seconds for s in samples], "charts": charts}).replace("<", "\\u003c")
    parts = {
        "GPU": escape(samples[0].gpu_name),
        "SUMMARY": f"{_duration(samples[-1].seconds)} recorded, {len(samples)} readings",
        "VERDICT": _finding(first, "h1"),
        "OTHERS": "<h2>Also found</h2>" + "".join(_finding(f, "h3") for f in others) if others else "",
        "TILES": _tiles(analysis.active or samples),
        "TILES_NOTE": "Typical values while a game was running" if analysis.active else "Typical values",
        "CHARTS": "".join(_chart_card(i, c) for i, c in enumerate(charts)),
        "TABLE": _table(samples, charts),
        "DATA": data,
    }
    page = _TEMPLATE
    # DATA goes last so that nothing inside it is treated as a placeholder.
    for name, value in parts.items():
        page = page.replace(f"[[{name}]]", value)
    return page


def _duration(seconds: float) -> str:
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes} min {rest} s" if minutes else f"{rest} s"


def _finding(finding: Finding, heading: str) -> str:
    fixes = "".join(f"<li>{escape(fix)}</li>" for fix in finding.fixes)
    return (
        f'<section class="finding {finding.severity}">'
        f'<p class="badge"><span class="icon" aria-hidden="true">{_ICONS[finding.severity]}</span>'
        f"{_LABELS[finding.severity]}</p>"
        f"<{heading}>{escape(finding.title)}</{heading}><p>{escape(finding.evidence)}</p>"
        + (f"<p class='try'>What to try</p><ul>{fixes}</ul>" if fixes else "")
        + "</section>"
    )


def _tiles(samples: list[Sample]) -> str:
    specs = [
        ("GPU use", "gpu_util", "%", 1),
        ("GPU temperature", "gpu_temp", " °C", 1),
        ("GPU power", "gpu_power", " W", 1),
        ("GPU clock", "gpu_clock", " MHz", 1),
        ("Busiest CPU core", "cpu_max_core", "%", 1),
        ("Memory use", "ram_util", "%", 1),
    ]
    tiles = []
    for label, name, unit, scale in specs:
        values = [v for s in samples if (v := getattr(s, name)) is not None]
        text = f"{median(values) * scale:,.0f}{unit}" if values else "Not reported"
        tiles.append(f"<div class='tile'><dt>{label}</dt><dd>{text}</dd></div>")
    return "".join(tiles)


def _charts(samples: list[Sample]) -> list[dict]:
    def column(name: str, scale: float = 1) -> list[float | None]:
        return [None if (v := getattr(s, name)) is None else round(v * scale, 2) for s in samples]

    def reference(name: str, label: str, scale: float = 1) -> dict | None:
        values = [v for v in column(name, scale) if v is not None]
        return {"name": label, "value": median(values)} if values else None

    charts = [
        {
            "title": "How busy the GPU and CPU were",
            "unit": "%",
            "max": 100,
            "series": [
                {"name": "GPU", "values": column("gpu_util")},
                {"name": "Busiest CPU core", "values": column("cpu_max_core")},
            ],
        },
        {
            "title": "GPU power",
            "unit": " W",
            "series": [{"name": "Power", "values": column("gpu_power")}],
            "reference": reference("power_limit", "Typical limit"),
        },
        {
            "title": "GPU temperature",
            "unit": " °C",
            "series": [{"name": "Temperature", "values": column("gpu_temp")}],
        },
        {
            "title": "GPU clock speed",
            "unit": " MHz",
            "series": [{"name": "Clock", "values": column("gpu_clock")}],
        },
        {
            "title": "Video memory used",
            "unit": " GB",
            "series": [{"name": "Used", "values": column("vram_used", 1 / 1024)}],
            "reference": reference("vram_total", "Total", 1 / 1024),
        },
    ]
    return [c for c in charts if any(v is not None for s in c["series"] for v in s["values"])]


def _chart_card(index: int, chart: dict) -> str:
    legend = ""
    if len(chart["series"]) > 1:
        legend = "<p class='legend'>" + "".join(
            f"<span><i class='key s{i + 1}'></i>{escape(s['name'])}</span>" for i, s in enumerate(chart["series"])
        ) + "</p>"
    title = escape(chart["title"])
    return (
        f"<figure><figcaption>{title}</figcaption>{legend}"
        f"<div class='plot' data-chart='{index}' tabindex='0' role='group' "
        f"aria-label='{title}. Use the left and right arrow keys to read values.'></div></figure>"
    )


def _table(samples: list[Sample], charts: list[dict]) -> str:
    columns: list[tuple[str, list[float | None]]] = []
    for chart in charts:
        unit = chart["unit"].strip()
        for series in chart["series"]:
            columns.append((f"{series['name']} ({unit})", series["values"]))
        if chart.get("reference"):
            ref = chart["reference"]
            columns.append((f"{ref['name']} ({unit})", [ref["value"]] * len(samples)))
    head = "".join(f"<th scope='col'>{escape(name)}</th>" for name, _ in columns)
    rows = "".join(
        f"<tr><td>{s.seconds:g}</td>"
        + "".join(f"<td>{'–' if values[i] is None else format(values[i], ',.4g' if values[i] < 1000 else ',.0f')}</td>" for _, values in columns)
        + "</tr>"
        for i, s in enumerate(samples)
    )
    return f"<table><thead><tr><th scope='col'>Seconds</th>{head}</tr></thead><tbody>{rows}</tbody></table>"


_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>fpswhy report</title>
<style>
:root { color-scheme: light; --page:#f9f9f9; --surface:#fff; --ink:#191919; --ink2:#666; --grid:#e7e7e7;
  --axis:#c2c2c2; --border:rgba(11,11,11,.1); --s1:#257de0; --s2:#f47230; }
@media (prefers-color-scheme: dark) { :root { color-scheme: dark; --page:#0b0b0b; --surface:#191919;
  --ink:#efefef; --ink2:#9c9c9c; --grid:#303030; --axis:#474747; --border:rgba(255,255,255,.1);
  --s1:#338ced; --s2:#e76624; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--page); color:var(--ink); font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif; }
main { max-width:1080px; margin:0 auto; padding:32px 20px 64px; }
header { display:flex; flex-wrap:wrap; justify-content:space-between; gap:4px 24px; color:var(--ink2); font-size:14px; margin-bottom:16px; }
header strong { color:var(--ink); }
h1 { font-size:clamp(26px,4vw,38px); line-height:1.15; margin:0 0 8px; text-wrap:balance; }
h2 { font-size:20px; margin:40px 0 12px; }
h3 { font-size:17px; margin:0 0 4px; }
.finding { background:var(--surface); border:1px solid var(--border); border-radius:12px; padding:20px 24px; margin-bottom:12px; }
.finding p { margin:0; max-width:68ch; }
.finding ul { margin:4px 0 0; padding-left:20px; max-width:68ch; }
.finding .try { margin-top:14px; font-weight:600; }
.finding .badge { display:flex; align-items:center; gap:8px; font-size:14px; color:var(--ink2); margin-bottom:8px; }
.icon { display:inline-grid; place-items:center; width:20px; height:20px; border-radius:50%; font-size:12px; font-weight:700; color:#fff; background:#666; }
.critical .icon { background:#dc3c3d; } .warning .icon { background:#fbb315; color:#0b0b0b; } .good .icon { background:#0aac23; }
.tiles { display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:12px; margin:0; }
.tile, figure { background:var(--surface); border:1px solid var(--border); border-radius:12px; }
.tile { padding:14px 16px; } .tile dt { font-size:14px; color:var(--ink2); } .tile dd { margin:0; font-size:24px; font-weight:600; }
.charts { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,440px),1fr)); gap:12px; }
figure { margin:0; padding:16px; min-width:0; } figure:first-child { grid-column:1/-1; }
figcaption { font-weight:600; }
.legend { display:flex; flex-wrap:wrap; gap:16px; margin:4px 0 0; font-size:14px; color:var(--ink2); }
.key { display:inline-block; width:16px; height:2px; margin-right:6px; vertical-align:middle; }
.key.s1 { background:var(--s1); } .key.s2 { background:var(--s2); } .key.ref { border-top:2px dashed var(--ink2); height:0; }
.plot { position:relative; height:220px; margin-top:8px; border-radius:4px; }
.plot:focus-visible { outline:2px solid var(--s1); outline-offset:4px; }
.plot svg { display:block; width:100%; height:100%; }
.plot text { fill:var(--ink2); font-size:12px; font-variant-numeric:tabular-nums; }
.tip { position:absolute; top:4px; pointer-events:none; background:var(--surface); border:1px solid var(--axis); border-radius:8px; padding:8px 10px; font-size:13px; white-space:nowrap; }
.tip div { color:var(--ink2); } .tip b { color:var(--ink); }
details { margin-top:24px; } summary { cursor:pointer; }
.scroll { overflow:auto; max-height:420px; margin-top:12px; }
table { border-collapse:collapse; font-size:13px; font-variant-numeric:tabular-nums; }
th,td { padding:6px 12px; text-align:right; border-bottom:1px solid var(--grid); white-space:nowrap; }
th { position:sticky; top:0; background:var(--page); }
footer { margin-top:32px; font-size:14px; color:var(--ink2); max-width:75ch; }
</style>
</head>
<body>
<main>
<header><strong>[[GPU]]</strong><span>[[SUMMARY]]</span></header>
[[VERDICT]]
[[OTHERS]]
<h2>[[TILES_NOTE]]</h2>
<dl class="tiles">[[TILES]]</dl>
<h2>The evidence</h2>
<div class="charts">[[CHARTS]]</div>
<details><summary>Show every reading</summary><div class="scroll" tabindex="0" role="region" aria-label="Every reading">[[TABLE]]</div></details>
<footer>fpswhy reads hardware sensors only. It does not measure FPS, and its findings are likely
explanations rather than proof. Change one thing at a time, then record again.</footer>
</main>
<script id="data" type="application/json">[[DATA]]</script>
<script>
"use strict";
const { seconds, charts } = JSON.parse(document.getElementById("data").textContent);
const NS = "http://www.w3.org/2000/svg";
const PAD = { left: 48, right: 12, top: 18, bottom: 24 };

function add(parent, name, attributes, text) {
  const node = document.createElementNS(NS, name);
  for (const key in attributes) node.setAttribute(key, attributes[key]);
  if (text !== undefined) node.textContent = text;
  parent.append(node);
  return node;
}
function niceStep(range, count) {
  const raw = range / count, power = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 2.5, 5, 10].map(m => m * power).find(step => step >= raw);
}
const show = value => value.toLocaleString("en", { maximumFractionDigits: 1 });

function draw(plot) {
  const chart = charts[plot.dataset.chart], ref = chart.reference;
  const width = plot.clientWidth, height = plot.clientHeight;
  if (!width) return;
  plot.replaceChildren();
  const values = chart.series.flatMap(s => s.values).filter(v => v !== null);
  if (ref) values.push(ref.value);
  const step = niceStep(chart.max || Math.max(...values, 1) * 1.05, 4);
  const top = chart.max || Math.ceil(Math.max(...values, 1) * 1.05 / step) * step;
  const end = seconds[seconds.length - 1], start = Math.min(seconds[0], end);
  const x = t => PAD.left + (end > start ? (t - start) / (end - start) : 0.5) * (width - PAD.left - PAD.right);
  const y = v => height - PAD.bottom - v / top * (height - PAD.top - PAD.bottom);
  const svg = add(plot, "svg", { "aria-hidden": "true" });

  for (let v = 0; v <= top + step / 1000; v += step) {
    add(svg, "line", { x1: PAD.left, x2: width - PAD.right, y1: y(v), y2: y(v), stroke: v ? "var(--grid)" : "var(--axis)" });
    add(svg, "text", { x: PAD.left - 8, y: y(v) + 4, "text-anchor": "end" }, show(v));
  }
  const timeStep = Math.max(1, niceStep(Math.max(end - start, 1), Math.max(2, width / 110)));
  for (let t = Math.ceil(start / timeStep) * timeStep; t <= end; t += timeStep)
    add(svg, "text", { x: x(t), y: height - 6, "text-anchor": x(t) > width - 30 ? "end" : "middle" }, show(t) + " s");
  if (ref) {
    add(svg, "line", { x1: PAD.left, x2: width - PAD.right, y1: y(ref.value), y2: y(ref.value), stroke: "var(--ink2)", "stroke-width": 1.5, "stroke-dasharray": "6 4" });
    add(svg, "text", { x: width - PAD.right, y: y(ref.value) - 5, "text-anchor": "end" }, `${ref.name} ${show(ref.value)}${chart.unit}`);
  }
  chart.series.forEach((series, i) => {
    let path = "", pen = "M";
    series.values.forEach((v, n) => {
      if (v === null) { pen = "M"; return; }
      path += `${pen}${x(seconds[n]).toFixed(1)},${y(v).toFixed(1)}`;
      pen = "L";
    });
    add(svg, "path", { d: path, fill: "none", stroke: `var(--s${i + 1})`, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" });
  });

  const hover = add(svg, "g", { visibility: "hidden" });
  const hair = add(hover, "line", { y1: PAD.top, y2: height - PAD.bottom, stroke: "var(--axis)" });
  const dots = chart.series.map((_, i) => add(hover, "circle", { r: 4, fill: `var(--s${i + 1})`, stroke: "var(--surface)", "stroke-width": 2 }));
  const tip = document.createElement("div");
  tip.className = "tip"; tip.hidden = true; tip.setAttribute("role", "status");
  plot.append(tip);

  function row(key, value, name) {
    const line = document.createElement("div"), mark = document.createElement("i"), strong = document.createElement("b");
    mark.className = "key " + key;
    strong.textContent = value === null ? "Not reported" : show(value) + chart.unit;
    line.append(mark, strong, " " + name);
    return line;
  }
  function select(n) {
    plot.selected = n;
    const px = x(seconds[n]);
    hair.setAttribute("x1", px); hair.setAttribute("x2", px);
    const time = document.createElement("div");
    time.textContent = show(seconds[n]) + " s";
    tip.replaceChildren(time);
    chart.series.forEach((series, i) => {
      const v = series.values[n];
      dots[i].setAttribute("visibility", v === null ? "hidden" : "inherit");
      if (v !== null) { dots[i].setAttribute("cx", px); dots[i].setAttribute("cy", y(v)); }
      tip.append(row("s" + (i + 1), v, series.name));
    });
    if (ref) tip.append(row("ref", ref.value, ref.name));
    hover.setAttribute("visibility", "visible");
    tip.hidden = false;
    tip.style.left = Math.max(0, px + 12 + tip.offsetWidth > width ? px - 12 - tip.offsetWidth : px + 12) + "px";
  }
  function clear() { hover.setAttribute("visibility", "hidden"); tip.hidden = true; }

  plot.onpointermove = event => {
    const px = event.clientX - plot.getBoundingClientRect().left;
    let best = 0;
    seconds.forEach((t, n) => { if (Math.abs(x(t) - px) < Math.abs(x(seconds[best]) - px)) best = n; });
    select(best);
  };
  plot.onpointerleave = clear;
  plot.onblur = clear;
  plot.onfocus = () => { if (plot.matches(":focus-visible")) select(plot.selected || 0); };
  plot.onkeydown = event => {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!move) return;
    event.preventDefault();
    select(Math.min(seconds.length - 1, Math.max(0, (plot.selected || 0) + move)));
  };
}
const resize = new ResizeObserver(entries => entries.forEach(entry => draw(entry.target)));
document.querySelectorAll(".plot").forEach(plot => resize.observe(plot));
</script>
</body>
</html>
"""
