#!/usr/bin/env python3
"""Self-contained HTML report for a comparison result (standard library only).

One file, no JavaScript, no external fonts, scripts, images or stylesheets. Charts are hand-written SVG.
The page follows the reader's light or dark preference (``prefers-color-scheme``).

Usage: ``python3 scripts/report_html.py results.json -o report.html [--lang en|es]``
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import safepath  # noqa: E402
import stats  # noqa: E402

UI: dict[str, dict[str, Any]] = {
    "en": {
        "title": "Comparison report",
        "lang": "en",
        "simulated": "Simulated data: these numbers come from a scripted stand-in for Claude, not from real runs.",
        "task": "Test task",
        "model": "Model",
        "runs_per_arm": "Runs per arm",
        "verify": "Success means",
        "generated": "Generated",
        "results_h": "Results by arm",
        "success_h": "Success rate",
        "success_sub": "Success rate: share of runs where the verification command passed (whiskers: 95 % Wilson interval).",
        "duration_h": "Duration",
        "duration_sub": "Duration and cost: means per run (whiskers: 95 % bootstrap interval).",
        "cost_h": "Cost",
        "cost_sub": "Cost is what Claude reported, in US dollars.",
        "verdicts_h": "Verdict per candidate",
        "candidate": "Candidate",
        "success": "Success",
        "delta": "vs baseline",
        "p": "Fisher p",
        "cost_delta": "Cost change",
        "time_delta": "Time change",
        "verdict": "Verdict",
        "diffs_h": "What each arm changed",
        "diffs_sub": "One representative run per arm: the outcome shared by most runs, closest to the median duration.",
        "runs_h": "Every run",
        "arm": "Arm",
        "run": "Run",
        "result": "Result",
        "passed": "passed",
        "failed": "failed",
        "duration": "Duration",
        "cost": "Cost",
        "tokens": "Tokens in/out",
        "files": "Files",
        "lines": "Lines",
        "error": "Note",
        "no_changes": "No file changes",
        "not_run": "not run",
        "not_measured": "not measured",
        "errors_h": "This test has runs that ended in an error",
        "na": "n/a",
        "baseline": "baseline",
        "kind_skill": "skill",
        "kind_plugin": "plugin",
        "kind_baseline": "nothing installed",
        "limits_h": "How to read this",
        "limits": [
            "With a handful of runs, only huge differences can be proven. With N=3 per arm the smallest possible Fisher "
            'p-value is 0.10, so "not enough evidence" is the honest answer to most small trials.',
            "The task is small and invented to be representative: a result here does not guarantee the same result on your "
            "real project. Use it to rule candidates in or out, not as a benchmark.",
            "Models are not deterministic. Repeat the trial with more runs before relying on a small difference.",
            "A clean safety scan is a heuristic filter, not a guarantee. Running third-party code is risky: use a container.",
        ],
        "risk": "scan risk",
        "bottom": "Bottom line",
        "warnings": "Warnings",
        "skip": "Skip to the recommendation",
        "n_note": "N",
        "diff_baseline": "baseline",
        "show_runs": "Show the individual runs",
        "chart_success": "Success rate by arm",
        "chart_duration": "Mean duration by arm in seconds",
        "chart_cost": "Mean cost by arm in US dollars",
        "options_h": "What each option produced",
        "options_sub": "What each option left in the project: diff, changed files, tests and, for design tasks, the "
        "resulting page (scripts disabled).",
        "tests": "Tests",
        "tests_na": "no count",
        "tests_passed": "passed",
        "tests_failed": "failed",
        "changed_files": "Changed files",
        "attempt": "Attempt",
        "preview": "Preview (no scripts)",
        "patch_truncated": "The diff was cut when stored (200 KB cap).",
        "has_scripts": "Contains scripts: they do not run here.",
        "no_preview": "No preview",
    },
    "es": {
        "title": "Reporte de comparación",
        "lang": "es",
        "simulated": "Datos simulados: estos números vienen de un Claude de guion, no de corridas reales.",
        "task": "Tarea de prueba",
        "model": "Modelo",
        "runs_per_arm": "Corridas por brazo",
        "verify": "Éxito significa",
        "generated": "Generado",
        "results_h": "Resultados por brazo",
        "success_h": "Tasa de éxito",
        "success_sub": "Tasa de éxito: parte de las corridas en que pasó la verificación (líneas: intervalo de Wilson al 95 %).",
        "duration_h": "Duración",
        "duration_sub": "Duración y costo: promedios por corrida (líneas: intervalo bootstrap al 95 %).",
        "cost_h": "Costo",
        "cost_sub": "El costo es el que reportó Claude, en dólares.",
        "verdicts_h": "Veredicto por candidato",
        "candidate": "Candidato",
        "success": "Éxito",
        "delta": "vs baseline",
        "p": "p de Fisher",
        "cost_delta": "Cambio de costo",
        "time_delta": "Cambio de tiempo",
        "verdict": "Veredicto",
        "diffs_h": "Qué cambió cada brazo",
        "diffs_sub": "Una corrida representativa por brazo: el resultado que comparte "
        "la mayoría, la más cercana a la duración mediana.",
        "runs_h": "Todas las corridas",
        "arm": "Brazo",
        "run": "Corrida",
        "result": "Resultado",
        "passed": "pasó",
        "failed": "falló",
        "duration": "Duración",
        "cost": "Costo",
        "tokens": "Tokens ent./sal.",
        "files": "Archivos",
        "lines": "Líneas",
        "error": "Nota",
        "no_changes": "Sin cambios en archivos",
        "not_run": "no se corrió",
        "not_measured": "sin medir",
        "errors_h": "Esta prueba tiene corridas que terminaron en error",
        "na": "n/d",
        "baseline": "baseline",
        "kind_skill": "skill",
        "kind_plugin": "plugin",
        "kind_baseline": "nada instalado",
        "limits_h": "Cómo leer esto",
        "limits": [
            "Con pocas corridas solo se pueden probar diferencias enormes. Con N=3 por brazo el menor p de Fisher posible es "
            "0.10, así que «sin evidencia suficiente» es la respuesta honesta en la mayoría de las pruebas chicas.",
            "La tarea es pequeña e inventada para ser representativa: un resultado aquí no garantiza lo mismo en tu proyecto "
            "real. Úsalo para descartar o considerar candidatos, no como benchmark.",
            "Los modelos no son deterministas. Repite la prueba con más corridas antes de fiarte de una diferencia pequeña.",
            "Un escaneo limpio es un filtro heurístico, no una garantía. Correr código de terceros es riesgoso: usa un contenedor.",
        ],
        "risk": "riesgo del escaneo",
        "bottom": "En resumen",
        "warnings": "Avisos",
        "skip": "Ir a la recomendación",
        "n_note": "N",
        "diff_baseline": "baseline",
        "show_runs": "Mostrar cada corrida",
        "chart_success": "Tasa de éxito por brazo",
        "chart_duration": "Duración promedio por brazo en segundos",
        "chart_cost": "Costo promedio por brazo en dólares",
        "options_h": "Qué produjo cada opción",
        "options_sub": "Lo que cada opción dejó en el proyecto: diff, archivos cambiados, pruebas y, en tareas de diseño, "
        "la página resultante (sin scripts).",
        "tests": "Pruebas",
        "tests_na": "sin conteo",
        "tests_passed": "pasaron",
        "tests_failed": "fallaron",
        "changed_files": "Archivos cambiados",
        "attempt": "Intento",
        "preview": "Vista previa (sin scripts)",
        "patch_truncated": "El diff se cortó al guardarlo (tope de 200 KB).",
        "has_scripts": "Contiene scripts: no se ejecutan aquí.",
        "no_preview": "Sin vista previa",
    },
}

CSS = """
:root{color-scheme:light dark;--bg:#f6f7f9;--panel:#fff;--ink:#16181d;--muted:#5d6572;--line:#dfe3ea;--grid:#e8ebf0;
--accent:#2457d6;--good:#17795e;--bad:#b3261e;--warn:#8a5a00;--code:#f3f5f8;--add:#e3f6ea;--add-ink:#0f5132;
--del:#fbe7e7;--del-ink:#7a1c1c;--hunk:#e8eefc;--c-base:#8b93a1;--c0:#2457d6;--c1:#d17a14;--c2:#7a4fd1;--c3:#139a78;
--shadow:0 1px 2px rgba(20,24,32,.06),0 6px 24px rgba(20,24,32,.05)}
@media (prefers-color-scheme:dark){:root{--bg:#0f1115;--panel:#171a21;--ink:#eceef2;--muted:#9aa3b2;--line:#2a2f3a;
--grid:#232834;--accent:#7aa2ff;--good:#52d1a6;--bad:#ff8a80;--warn:#f0b955;--code:#11141a;--add:#12301f;--add-ink:#9be3b8;
--del:#3a1717;--del-ink:#ffb4ab;--hunk:#1b2640;--c-base:#8b93a1;--c0:#7aa2ff;--c1:#f0a04b;--c2:#b79bff;--c3:#4fd1ae;
--shadow:none}}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
.page{max-width:1080px;margin:0 auto;padding:40px 20px 72px}
header{margin-bottom:28px}
.eyebrow{font-size:12px;letter-spacing:.12em;text-transform:uppercase;color:var(--muted);font-weight:600}
h1{font-size:clamp(26px,4vw,38px);line-height:1.15;margin:6px 0 14px;letter-spacing:-.02em}
h2{font-size:20px;margin:0 0 4px;letter-spacing:-.01em}
.sub{margin:0 0 16px;color:var(--muted);font-size:14px}
.meta{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:0;padding:0;list-style:none}
.meta li{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:10px 14px}
.meta li.wide{grid-column:1/-1}
.meta b{display:block;font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);font-weight:600}
.meta span{font-size:14px;overflow-wrap:anywhere}
.meta code,.verify{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:13px}
.alert{border:1px solid var(--bad);border-left-width:5px;border-radius:12px;padding:12px 16px;margin:0 0 16px;font-size:15px;
background:var(--panel);overflow-wrap:anywhere}
.alert b{display:block;color:var(--bad);margin-bottom:2px}
.banner{border:1px dashed var(--warn);color:var(--warn);border-radius:12px;padding:10px 14px;margin:0 0 16px;font-size:14px;font-weight:600}
.callout{background:var(--panel);border:1px solid var(--line);border-left:5px solid var(--accent);border-radius:12px;
padding:16px 20px;margin:0 0 28px;box-shadow:var(--shadow);font-size:18px;font-weight:600;line-height:1.4}
.callout.none{border-left-color:var(--muted)}
.callout small{display:block;font-weight:400;color:var(--muted);font-size:13px;margin-top:6px}
section{background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:22px 22px 20px;margin:0 0 20px;box-shadow:var(--shadow)}
.charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));gap:18px}
figure{margin:0}
figcaption{font-size:14px;font-weight:600;margin-bottom:2px}
svg.chart{display:block;width:100%;height:auto;max-width:440px;margin:0 auto}
.chart text{font:12px system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;fill:var(--muted)}
.chart .val{fill:var(--ink);font-weight:600}
.chart .axis{stroke:var(--line);stroke-width:1}
.chart .grid{stroke:var(--grid);stroke-width:1}
.chart .whisker{stroke:var(--ink);stroke-width:1.6;opacity:.75;fill:none}
.chart .cb{fill:var(--c-base)}.chart .c0{fill:var(--c0)}.chart .c1{fill:var(--c1)}.chart .c2{fill:var(--c2)}.chart .c3{fill:var(--c3)}
.chart .hatch{fill:none;stroke:var(--muted);stroke-dasharray:4 3;stroke-width:1.2}
.table-wrap{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:14px}
th,td{text-align:left;padding:9px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);font-weight:600;white-space:nowrap}
td:first-child{min-width:130px}
td.num{font-variant-numeric:tabular-nums;white-space:nowrap}
.tag{display:inline-block;border-radius:999px;padding:2px 10px;font-size:12px;font-weight:700;border:1px solid currentColor;white-space:nowrap}
.tag.clear_improvement{color:var(--good)}.tag.worse{color:var(--bad)}.tag.insufficient,.tag.no_runs{color:var(--warn)}
.tag.not_measured{color:var(--bad)}
.tag.blocked{color:var(--bad)}
.detail{display:block;color:var(--muted);font-size:12.5px;margin-top:4px}
.pair{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:14px;margin:0 0 22px}
.pair h3{font-size:14px;margin:0 0 4px}
.pair .caption{font-size:12.5px;color:var(--muted);margin:0 0 6px}
.option{border:1px solid var(--line);border-radius:12px;background:var(--panel);padding:14px 16px;margin:0 0 16px}
.option h3{font-size:15px;margin:0 0 4px}.option .facts{font-size:13px;color:var(--muted);margin:0 0 8px}
.option ul.files{margin:0 0 10px;padding-left:18px;font-size:13px}.option details{margin:10px 0 0}
iframe.preview{display:block;width:100%;height:420px;border:1px solid var(--line);border-radius:10px;background:#fff;margin:8px 0}
pre.diff{margin:0;background:var(--code);border:1px solid var(--line);border-radius:10px;padding:10px 0;overflow-x:auto;
font:12.5px/1.5 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;min-height:56px}
pre.diff span{display:block;padding:0 12px;white-space:pre}
pre.diff .add{background:var(--add);color:var(--add-ink)}pre.diff .del{background:var(--del);color:var(--del-ink)}
pre.diff .hunk{background:var(--hunk);color:var(--muted)}pre.diff .meta{color:var(--muted)}
.empty{color:var(--muted);padding:12px;font-size:13px;font-family:inherit}
details summary{cursor:pointer;font-weight:600;font-size:14px}
ul.limits{margin:8px 0 0;padding-left:20px;color:var(--muted);font-size:14px}ul.limits li{margin:4px 0}
.bottom{background:var(--ink);color:var(--bg);border-radius:14px;padding:18px 22px;font-size:17px;font-weight:600;margin-top:22px}
.bottom b{display:block;font-size:11px;letter-spacing:.1em;text-transform:uppercase;opacity:.7;margin-bottom:4px}
a.skip{position:absolute;left:-999px}a.skip:focus{left:12px;top:12px;background:var(--panel);padding:6px 10px;z-index:2}
.warn{color:var(--warn);font-size:14px;margin:0 0 12px;overflow-wrap:anywhere}
@media (max-width:760px){.pair{grid-template-columns:minmax(0,1fr)}.page{padding:24px 14px 56px}section{padding:18px 14px}}
/* narrow screens: each table row becomes a small card, so nothing is cut off at the right edge */
@media (max-width:640px){
.table-wrap{overflow-x:visible}
table,tbody,tr,td{display:block;width:100%}
thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
tr{border:1px solid var(--line);border-radius:10px;padding:8px 12px;margin:0 0 10px}
td{border:0;padding:4px 0;display:flex;gap:12px;justify-content:space-between;align-items:baseline;overflow-wrap:anywhere}
td:first-child{min-width:0}
td.num{white-space:normal}
td::before{content:attr(data-label);flex:0 0 42%;font-size:11px;letter-spacing:.06em;text-transform:uppercase;
color:var(--muted);font-weight:600}
td>div{text-align:right;min-width:0}
td.lead{display:block;font-size:15px}td.lead::before{display:none}td.lead>div{text-align:left}
td.note{display:block}td.note>div{text-align:left;margin-top:2px}
td.empty-cell{display:none}
.callout{font-size:16px;padding:14px 16px}.bottom{font-size:16px;padding:16px}
}
@media print{body{background:#fff}section,.callout{box-shadow:none}}
"""

# --------------------------------------------------------------------------- helpers


def fmt_seconds(value: float | None, na: str) -> str:
    return na if value is None else (f"{value:.1f} s" if value < 100 else f"{value:.0f} s")


def fmt_usd(value: float | None, na: str) -> str:
    if value is None:
        return na
    return f"${value:.3f}" if value < 1 else f"${value:.2f}"


def fmt_pct(value: float | None, na: str) -> str:
    if value is None:
        return na
    sign = "+" if value > 0 else ("−" if value < 0 else "")
    return f"{sign}{abs(value) * 100:.0f} %"


def nice_step(raw: float) -> float:
    """A tidy tick step (1, 2, 2.5 or 5 times a power of ten) at least as large as ``raw``."""
    import math

    if raw <= 0:
        return 1.0
    magnitude = 10 ** math.floor(math.log10(raw))
    for factor in (1, 2, 2.5, 5, 10):
        if raw <= factor * magnitude * (1 + 1e-9):
            return factor * magnitude
    return 10 * magnitude


def tick_values(top: float) -> list[float]:
    return [top * i / 4 for i in range(5)]


def bar_chart(items: list[dict], top: float, label_fmt, aria: str, axis_fmt) -> str:
    """Vertical bars with optional whiskers. Each item: label, value, low, high, cls, blocked, sub."""
    width, height = 400, 290
    left, right, up, down = 58, 10, 24, 56
    plot_w, plot_h = width - left - right, height - up - down
    slot = plot_w / max(1, len(items))
    bar_w = min(74.0, slot * 0.56)
    max_chars = max(8, int(slot / 6.6))

    def y(value: float) -> float:
        return up + plot_h * (1 - min(max(value, 0.0), top) / top)

    parts = [
        f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" aria-label="{escape(aria, quote=True)}">',
        f"<title>{escape(aria)}</title>",
    ]
    for tick in tick_values(top):
        parts.append(f'<line class="grid" x1="{left}" x2="{width - right}" y1="{y(tick):.1f}" y2="{y(tick):.1f}"/>')
        parts.append(f'<text x="{left - 8}" y="{y(tick) + 4:.1f}" text-anchor="end">{escape(axis_fmt(tick))}</text>')
    parts.append(f'<line class="axis" x1="{left}" x2="{width - right}" y1="{y(0):.1f}" y2="{y(0):.1f}"/>')
    for index, item in enumerate(items):
        cx = left + slot * (index + 0.5)
        x0 = cx - bar_w / 2
        label = escape(item["label"])
        if len(item["label"]) > max_chars:
            label = escape(item["label"][: max_chars - 1] + "…")
        empty = item.get("blocked") or item["value"] is None
        note_below = empty and len(item.get("sub") or "") > 8  # a long note does not fit inside the box: it goes under the name
        if empty:
            parts.append(f'<rect class="hatch" x="{x0:.1f}" y="{y(0) - 28:.1f}" width="{bar_w:.1f}" height="28" rx="4"/>')
            if not note_below:
                parts.append(f'<text x="{cx:.1f}" y="{y(0) - 10:.1f}" text-anchor="middle">{escape(item.get("sub", ""))}</text>')
        else:
            top_y = y(item["value"])
            parts.append(
                f'<rect class="{item["cls"]}" x="{x0:.1f}" y="{top_y:.1f}" width="{bar_w:.1f}" '
                f'height="{max(0.0, y(0) - top_y):.1f}" rx="4"/>'
            )
            low, high = item.get("low"), item.get("high")
            label_y = top_y - 7
            if low is not None and high is not None:
                yl, yh = y(low), y(high)
                parts.append(
                    f'<path class="whisker" d="M{cx:.1f} {yl:.1f}V{yh:.1f}M{cx - 7:.1f} {yl:.1f}H{cx + 7:.1f}'
                    f'M{cx - 7:.1f} {yh:.1f}H{cx + 7:.1f}"/>'
                )
                label_y = min(label_y, yh - 6)
            parts.append(
                f'<text class="val" x="{cx:.1f}" y="{max(14.0, label_y):.1f}" text-anchor="middle">'
                f"{escape(label_fmt(item))}</text>"
            )
        parts.append(f'<text x="{cx:.1f}" y="{y(0) + 18:.1f}" text-anchor="middle">{label}</text>')
        if item.get("sub") and (not empty or note_below):
            parts.append(f'<text x="{cx:.1f}" y="{y(0) + 34:.1f}" text-anchor="middle">{escape(item["sub"])}</text>')
    parts.append("</svg>")
    return "".join(parts)


def arm_class(index: int, kind: str) -> str:
    return "cb" if kind == "baseline" else f"c{(index - 1) % 4}"


def representative(runs: list[dict]) -> dict | None:
    """The run that looks most like the arm: majority outcome, closest to the median duration."""
    if not runs:
        return None
    passed = [r for r in runs if r.get("success")]
    pool = passed if len(passed) * 2 >= len(runs) else [r for r in runs if not r.get("success")]
    durations = sorted(r.get("duration_s") or 0 for r in pool)
    median = durations[len(durations) // 2]
    return min(pool, key=lambda r: (abs((r.get("duration_s") or 0) - median), r.get("rep", 0)))


def render_diff(diff: str, empty: str) -> str:
    if not diff.strip():
        return f'<pre class="diff"><span class="empty">{escape(empty)}</span></pre>'
    lines = []
    for line in diff.rstrip("\n").split("\n"):
        if line.startswith(("+++", "---", "Binary", "\\")):
            cls = "meta"
        elif line.startswith("@@"):
            cls = "hunk"
        elif line.startswith("+"):
            cls = "add"
        elif line.startswith("-"):
            cls = "del"
        else:
            cls = ""
        lines.append(f'<span class="{cls}">{escape(line) or " "}</span>')
    return '<pre class="diff">' + "".join(lines) + "</pre>"


IFRAME_CSP = "default-src 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:"
PAGE_CSP = "default-src 'none'; style-src 'unsafe-inline'; frame-src 'self' file:"


def read_patch(run: dict, results_dir: Path | None) -> tuple[str, bool]:
    """The stored diff of a run (from its patch file when readable), else the short one kept in results.json."""
    outputs = run.get("outputs") or {}
    truncated = bool(outputs.get("diff_truncated"))
    if results_dir is not None and outputs.get("diff_path"):
        try:
            path = safepath.resolve_inside(results_dir, outputs["diff_path"])
            if path.is_file() and path.stat().st_size <= 300_000:
                return path.read_text(encoding="utf-8", errors="replace"), truncated
        except (safepath.UnsafePath, OSError):
            pass
    return run.get("diff") or "", truncated


def preview_frame(run: dict, results_dir: Path | None, prefix: str, ui: dict) -> str:
    """An ``<iframe sandbox>`` (no scripts, no forms, no same-origin) for the entry page of a design run."""
    outputs = run.get("outputs") or {}
    entry = outputs.get("entry")
    if results_dir is None or not entry:
        return ""
    try:
        path = safepath.resolve_inside(results_dir, entry)
    except (safepath.UnsafePath, OSError):
        return ""
    if not path.is_file() or not any(a.get("path") == entry for a in outputs.get("artifacts") or []):
        return ""
    src = quote((prefix + "/" if prefix else "") + entry, safe="/")
    return (
        f'<iframe class="preview" sandbox="" csp="{escape(IFRAME_CSP)}" referrerpolicy="no-referrer" '
        f'loading="lazy" title="{escape(ui["preview"])}" src="{escape(src)}"></iframe>'
    )


def render_option_run(arm: dict, run: dict, ui: dict, na: str, results_dir: Path | None, prefix: str) -> str:
    outputs = run.get("outputs") or {}
    tests = outputs.get("tests") or {}
    if tests.get("passed") is None and tests.get("failed") is None:
        tests_text = f"{ui['tests']}: {ui['tests_na']}"
    else:
        tests_text = (
            f"{ui['tests']}: {tests.get('passed') or 0} {ui['tests_passed']}, {tests.get('failed') or 0} {ui['tests_failed']}"
        )
    outcome = ui["not_measured"] if stats.is_infrastructure_error(run) else ui["passed" if run["success"] else "failed"]
    facts = f"{ui['attempt']} #{run['rep']} · {outcome} · {tests_text} · +{run['lines_added']} −{run['lines_removed']}"
    files = outputs.get("changed_files") or []
    files_html = ""
    if files:
        files_html = (
            f'<p class="facts">{escape(ui["changed_files"])} ({len(files)})</p><ul class="files">'
            + "".join(f"<li><code>{escape(str(f.get('path')))}</code> ({escape(str(f.get('status')))})</li>" for f in files[:40])
            + "</ul>"
        )
    patch, truncated = read_patch(run, results_dir)
    note = f'<p class="facts">{escape(ui["patch_truncated"])}</p>' if truncated else ""
    frame = ""
    if arm_is_design(outputs):
        frame = preview_frame(run, results_dir, prefix, ui) or f'<p class="facts">{escape(ui["no_preview"])}</p>'
        if any(a.get("scripts") for a in outputs.get("artifacts") or []):
            frame += f'<p class="facts">{escape(ui["has_scripts"])}</p>'
    return f'<p class="facts">{escape(facts)}</p>{frame}{files_html}{note}{render_diff(patch, ui["no_changes"])}'


def arm_is_design(outputs: dict) -> bool:
    return bool(outputs.get("entry") or outputs.get("artifacts"))


def render_options(result: dict, ui: dict, na: str, results_dir: Path | None, prefix: str) -> tuple[str, bool]:
    """The "What each option produced" section. Second value: whether it contains an iframe."""
    cards = []
    for arm in result["arms"]:
        runs = arm["runs"]
        label = ui["baseline"] if arm["name"] == "baseline" else arm["name"]
        if arm.get("blocked") or not runs:
            cards.append(f'<div class="option"><h3>{escape(label)}</h3><p class="facts">{escape(ui["not_run"])}</p></div>')
            continue
        main = representative(runs)
        others = [r for r in runs if r is not main]
        if main is None:
            continue
        body = render_option_run(arm, main, ui, na, results_dir, prefix)
        more = "".join(
            f"<details><summary>{escape(ui['attempt'])} #{r['rep']}</summary>"
            f"{render_option_run(arm, r, ui, na, results_dir, prefix)}</details>"
            for r in others
        )
        cards.append(f'<div class="option"><h3>{escape(label)}</h3>{body}{more}</div>')
    html = "".join(cards)
    return html, "<iframe" in html


# --------------------------------------------------------------------------- page


def render(result: dict, lang: str | None = None, results_dir: Path | str | None = None, asset_prefix: str = "") -> str:
    """``results_dir`` is the folder holding results.json; with it the page can show stored diffs and design
    previews. ``asset_prefix`` is the path from the report file to that folder (empty when they are the same)."""
    results_dir = Path(results_dir) if results_dir is not None else None
    if lang not in UI:
        lang = result.get("lang") if result.get("lang") in UI else "en"
    assert lang is not None
    ui = UI[lang]
    analysis = stats.analyze(result, lang)
    arms = result["arms"]
    summaries = analysis["arms"]
    comparisons = {c["name"]: c for c in analysis["comparisons"]}
    na = ui["na"]
    classes = {a["name"]: arm_class(i, a["kind"]) for i, a in enumerate(arms)}

    def kind_label(arm: dict) -> str:
        return ui["kind_" + arm["kind"]]

    # charts
    success_items: list[dict] = []
    duration_items: list[dict] = []
    cost_items: list[dict] = []
    for arm in arms:
        s = summaries[arm["name"]]
        unmeasured = not arm["blocked"] and s["n"] == 0 and s["errors"] > 0
        base = {
            "label": arm["name"],
            "cls": classes[arm["name"]],
            "blocked": arm["blocked"],
            "sub": ui["not_run"] if arm["blocked"] else ui["not_measured"] if unmeasured else f"{s['successes']}/{s['n']}",
        }
        success_items.append(
            {
                **base,
                "value": None if unmeasured else s["rate"],
                "low": (s["rate_ci"] or [None, None])[0],
                "high": (s["rate_ci"] or [None, None])[1],
            }
        )
        for target, key in ((duration_items, "duration"), (cost_items, "cost")):
            stat = s[key]
            target.append(
                {
                    **base,
                    "value": stat["mean"] if stat else None,
                    "low": stat["low"] if stat else None,
                    "high": stat["high"] if stat else None,
                    "sub": ui["not_run"] if arm["blocked"] else ui["not_measured"] if unmeasured else ("" if stat else na),
                }
            )
    success_svg = bar_chart(
        success_items, 1.0, lambda i: f"{i['value'] * 100:.0f} %", ui["chart_success"], lambda t: f"{t * 100:.0f} %"
    )
    duration_top = 4 * nice_step(max([i["high"] for i in duration_items if i["value"] is not None] or [1.0]) / 4 * 1.08)
    cost_top = 4 * nice_step(max([i["high"] for i in cost_items if i["value"] is not None] or [0.01]) / 4 * 1.08)
    duration_svg = bar_chart(
        duration_items, duration_top, lambda i: fmt_seconds(i["value"], na), ui["chart_duration"], lambda t: f"{t:g}"
    )
    cost_svg = bar_chart(cost_items, cost_top, lambda i: fmt_usd(i["value"], na), ui["chart_cost"], lambda t: f"${t:.4g}")

    def cell(key: str, inner: str, cls: str = "") -> str:
        """One table cell; ``data-label`` is the column name shown on narrow screens."""
        classes_attr = f' class="{cls}"' if cls else ""
        return f'<td{classes_attr} data-label="{escape(ui[key], quote=True)}"><div>{inner}</div></td>'

    # verdict table
    rows = []
    for arm in arms:
        if arm["name"] == "baseline":
            continue
        c, s = comparisons[arm["name"]], summaries[arm["name"]]
        detail = " ".join(x for x in (c.get("detail"), c.get("need_n_text")) if x)
        if arm["blocked"]:
            detail = f"{arm.get('block_reason', '')} ({ui['risk']}: {arm['risk']})"
        diff_cell = na if c["rate_diff"] is None else f"{c['rate_diff'] * 100:+.0f} pp"
        p_cell = na if c["p_value"] is None else f"{c['p_value']:.3f}"
        rows.append(
            "<tr>"
            + cell(
                "candidate",
                f'<b>{escape(arm["name"])}</b><span class="detail">{escape(kind_label(arm))} · '
                f"{escape(ui['risk'])}: {escape(arm['risk'])}</span>",
                "lead",
            )
            + cell("success", f"{s['successes']}/{s['n']}", "num")
            + cell("delta", escape(diff_cell), "num")
            + cell("p", p_cell, "num")
            + cell("cost_delta", escape(fmt_pct(c.get("cost_change"), na)), "num")
            + cell("time_delta", escape(fmt_pct(c.get("duration_change"), na)), "num")
            + cell(
                "verdict",
                f'<span class="tag {c["verdict"]}">{escape(c["label"])}</span><span class="detail">{escape(detail)}</span>',
                "note",
            )
            + "</tr>"
        )
    verdict_table = (
        '<div class="table-wrap"><table><thead><tr>'
        + "".join(
            f"<th>{escape(ui[k])}</th>" for k in ("candidate", "success", "delta", "p", "cost_delta", "time_delta", "verdict")
        )
        + "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )

    # diffs
    baseline_arm = next(a for a in arms if a["name"] == "baseline")
    base_run = representative(baseline_arm["runs"])

    def run_caption(run: dict | None) -> str:
        if run is None:
            return ui["not_run"]
        outcome = ui["not_measured"] if stats.is_infrastructure_error(run) else ui["passed" if run["success"] else "failed"]
        return (
            f"#{run['rep']} · {outcome} · {fmt_seconds(run.get('duration_s'), na)} · "
            f"{fmt_usd(run.get('cost_usd'), na)} · {ui['files']}: {run['files_changed']}, "
            f"+{run['lines_added']} −{run['lines_removed']}"
        )

    pairs = []
    for arm in arms:
        if arm["name"] == "baseline":
            continue
        cand_run = representative(arm["runs"])
        pairs.append(
            '<div class="pair">'
            f'<div><h3>{escape(ui["diff_baseline"])}</h3><p class="caption">{escape(run_caption(base_run))}</p>'
            f"{render_diff(base_run['diff'] if base_run else '', ui['no_changes'])}</div>"
            f'<div><h3>{escape(arm["name"])}</h3><p class="caption">{escape(run_caption(cand_run))}</p>'
            f"{render_diff(cand_run['diff'] if cand_run else '', ui['no_changes'])}</div></div>"
        )

    options_html, has_frame = render_options(result, ui, na, results_dir, asset_prefix)
    csp = f'<meta http-equiv="Content-Security-Policy" content="{escape(PAGE_CSP)}">\n' if has_frame else ""

    # every run
    run_rows = []
    for arm in arms:
        for run in arm["runs"]:
            tokens = na if run.get("input_tokens") is None else f"{run['input_tokens']}/{run.get('output_tokens') or 0}"
            outcome = ui["not_measured"] if stats.is_infrastructure_error(run) else ui["passed" if run["success"] else "failed"]
            run_rows.append(
                "<tr>"
                + cell("arm", f"<b>{escape(arm['name'])}</b> #{run['rep']}", "lead")
                + cell("result", escape(outcome))
                + cell("duration", escape(fmt_seconds(run.get("duration_s"), na)), "num")
                + cell("cost", escape(fmt_usd(run.get("cost_usd"), na)), "num")
                + cell("tokens", escape(tokens), "num")
                + cell("files", str(run["files_changed"]), "num")
                + cell("lines", f"+{run['lines_added']} −{run['lines_removed']}", "num")
                + cell("error", escape(run.get("error") or ""), "note" if run.get("error") else "empty-cell")
                + "</tr>"
            )
    runs_table = (
        '<div class="table-wrap"><table><thead><tr>'
        + "".join(f"<th>{escape(ui[k])}</th>" for k in ("arm", "result", "duration", "cost", "tokens", "files", "lines", "error"))
        + "</tr></thead><tbody>"
        + "".join(run_rows)
        + "</tbody></table></div>"
    )

    recommendation = analysis["recommendation"]
    rec_class = "callout" if recommendation["action"] == "install" else "callout none"
    errors = analysis["errors"]
    alert = (
        f'<p class="alert" role="alert"><b>{escape(ui["errors_h"])}</b>{escape(errors["note"])}</p>' if errors["count"] else ""
    )
    n = result["repetitions"]
    warnings = "".join(f'<p class="warn">{escape(w)}</p>' for w in result.get("warnings") or [])
    banner = f'<p class="banner">{escape(ui["simulated"])}</p>' if result.get("simulated") else ""
    meta = [
        (ui["task"], f"<span>{escape(result['task'])}</span>"),
        (ui["model"], f"<span>{escape(result['model'])}</span>"),
        (ui["runs_per_arm"], f"<span>{n}</span>"),
        (ui["verify"], f"<span><code>{escape(result['verify'])}</code> → exit 0</span>"),
        (ui["generated"], f"<span>{escape(result.get('generated_at', ''))}</span>"),
    ]
    meta_html = "".join(
        f'<li class="wide"><b>{escape(k)}</b>{v}</li>' if i == 0 else f"<li><b>{escape(k)}</b>{v}</li>"
        for i, (k, v) in enumerate(meta)
    )
    limits = "".join(f"<li>{escape(item)}</li>" for item in ui["limits"])

    return f"""<!DOCTYPE html>
<html lang="{ui["lang"]}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
{csp}<title>{escape(ui["title"])}: {escape(result["name"])}</title>
<style>{CSS}</style>
</head>
<body>
<a class="skip" href="#bottom">{escape(ui["skip"])}</a>
<main class="page">
<header>
<div class="eyebrow">{escape(ui["title"])}</div>
<h1>{escape(result["name"])}</h1>
{banner}
<ul class="meta">{meta_html}</ul>
</header>
{alert}{warnings}
<p class="{rec_class}">{escape(recommendation["text"])}</p>
<section aria-labelledby="h-results">
<h2 id="h-results">{escape(ui["results_h"])}</h2>
<p class="sub">{escape(ui["success_sub"])} {escape(ui["duration_sub"])} {escape(ui["cost_sub"])}</p>
<div class="charts">
<figure><figcaption>{escape(ui["success_h"])}</figcaption>{success_svg}</figure>
<figure><figcaption>{escape(ui["duration_h"])}</figcaption>{duration_svg}</figure>
<figure><figcaption>{escape(ui["cost_h"])}</figcaption>{cost_svg}</figure>
</div>
</section>
<section aria-labelledby="h-verdicts">
<h2 id="h-verdicts">{escape(ui["verdicts_h"])}</h2>
{verdict_table}
</section>
<section aria-labelledby="h-diffs">
<h2 id="h-diffs">{escape(ui["diffs_h"])}</h2>
<p class="sub">{escape(ui["diffs_sub"])}</p>
{"".join(pairs)}
</section>
<section aria-labelledby="h-options">
<h2 id="h-options">{escape(ui["options_h"])}</h2>
<p class="sub">{escape(ui["options_sub"])}</p>
{options_html}
</section>
<section aria-labelledby="h-runs">
<details><summary id="h-runs">{escape(ui["show_runs"])}</summary>
{runs_table}
</details>
</section>
<section aria-labelledby="h-limits">
<h2 id="h-limits">{escape(ui["limits_h"])}</h2>
<ul class="limits">{limits}</ul>
</section>
<p class="bottom" id="bottom"><b>{escape(ui["bottom"])}</b>{escape(recommendation["text"])}</p>
</main>
</body>
</html>
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render a comparison result (results.json) as one HTML file.")
    parser.add_argument("results", help="results.json written by compare.py")
    parser.add_argument("-o", "--output", default="report.html")
    parser.add_argument("--lang", choices=sorted(UI), default=None)
    args = parser.parse_args(argv)
    results_path = Path(args.results)
    result = json.loads(results_path.read_text(encoding="utf-8"))
    prefix = os.path.relpath(results_path.resolve().parent, Path(args.output).resolve().parent).replace(os.sep, "/")
    page = render(result, args.lang, results_dir=results_path.resolve().parent, asset_prefix="" if prefix == "." else prefix)
    Path(args.output).write_text(page, encoding="utf-8")
    print(json.dumps({"ok": True, "report": args.output}))
    return 0


if __name__ == "__main__":
    import textio  # a sibling file; imported here so the module also loads on its own

    textio.utf8_stdout()
    sys.exit(main())
