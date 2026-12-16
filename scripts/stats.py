#!/usr/bin/env python3
"""Honest statistics for the comparison mode (standard library only).

* success rate            Wilson score interval
* duration and cost       mean with a percentile bootstrap interval (fixed seed, so the report is reproducible)
* candidate vs baseline   bootstrap interval of the difference of means, and Fisher's exact test
                          (two-sided) on the success counts
* verdict                 "clear improvement", "worse" or "not enough evidence", with the sample size that
                          would be needed to detect the observed difference

With very few repetitions almost nothing can be proven: with N=3 per arm the smallest possible Fisher
p-value is 0.1. The verdict says so instead of pretending.

Python 3.10+. Run ``python3 scripts/stats.py results.json`` to print the analysis of a result file.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from statistics import NormalDist

SEED = 20260101
ALPHA = 0.05
POWER = 0.80
BOOTSTRAP_ITERATIONS = 4000
MAX_N_REPORTED = 1000  # beyond this the report says "more than 1000"

# --------------------------------------------------------------------------- primitives


def wilson_interval(successes: int, n: int, confidence: float = 0.95) -> tuple[float, float]:
    """Wilson score interval for a proportion. Returns (0, 1) when n == 0 (nothing is known)."""
    if n <= 0:
        return (0.0, 1.0)
    z = NormalDist().inv_cdf(1 - (1 - confidence) / 2)
    p = successes / n
    denominator = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denominator
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return (max(0.0, centre - margin), min(1.0, centre + margin))


def fisher_exact_two_sided(a_success: int, a_n: int, b_success: int, b_n: int) -> float:
    """Two-sided Fisher exact test for two groups of pass/fail results.

    Sums the probability of every table with the same margins that is as likely or less likely than the
    observed one (the usual definition, same as R's fisher.test and scipy).
    """
    if min(a_n, b_n) <= 0:
        return 1.0
    total_success = a_success + b_success
    total = a_n + b_n

    def probability(x: int) -> float:
        return math.comb(total_success, x) * math.comb(total - total_success, a_n - x) / math.comb(total, a_n)

    low = max(0, a_n - (total - total_success))
    high = min(a_n, total_success)
    observed = probability(a_success)
    p_value = sum(probability(x) for x in range(low, high + 1) if probability(x) <= observed * (1 + 1e-9))
    return min(1.0, p_value)


def mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _resample_mean(values: list[float], rng: random.Random) -> float:
    n = len(values)
    return sum(values[int(rng.random() * n)] for _ in range(n)) / n


def _percentile(sorted_values: list[float], q: float) -> float:
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = q * (len(sorted_values) - 1)
    lower = int(math.floor(position))
    upper = min(lower + 1, len(sorted_values) - 1)
    return sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * (position - lower)


def bootstrap_mean_ci(
    values: list[float], iterations: int = BOOTSTRAP_ITERATIONS, seed: int = SEED, confidence: float = 0.95
) -> tuple[float, float, float] | None:
    """(mean, low, high) with a percentile bootstrap. ``None`` for an empty sample."""
    if not values:
        return None
    rng = random.Random(seed)
    means = sorted(_resample_mean(values, rng) for _ in range(iterations))
    tail = (1 - confidence) / 2
    return (sum(values) / len(values), _percentile(means, tail), _percentile(means, 1 - tail))


def bootstrap_diff_ci(
    candidate: list[float],
    baseline: list[float],
    iterations: int = BOOTSTRAP_ITERATIONS,
    seed: int = SEED,
    confidence: float = 0.95,
) -> tuple[float, float, float] | None:
    """(difference of means candidate - baseline, low, high); ``None`` if either sample is empty."""
    if not candidate or not baseline:
        return None
    rng = random.Random(seed)
    diffs = sorted(_resample_mean(candidate, rng) - _resample_mean(baseline, rng) for _ in range(iterations))
    tail = (1 - confidence) / 2
    observed = sum(candidate) / len(candidate) - sum(baseline) / len(baseline)
    return (observed, _percentile(diffs, tail), _percentile(diffs, 1 - tail))


def required_n_per_arm(
    rate_a: float, rate_b: float, n_a: int, n_b: int, alpha: float = ALPHA, power: float = POWER
) -> int | None:
    """Runs per arm needed to detect the observed gap (normal approximation, 80 % power).

    Rates are nudged away from 0 and 1 (add half a success and half a failure) so a perfect 3/3 does not
    make the estimate infinite. Returns ``None`` when there is no observed difference to detect.
    """
    if rate_a == rate_b:
        return None
    pa = (rate_a * n_a + 0.5) / (n_a + 1)
    pb = (rate_b * n_b + 0.5) / (n_b + 1)
    if abs(pa - pb) < 1e-9:
        return None
    normal = NormalDist()
    z_alpha = normal.inv_cdf(1 - alpha / 2)
    z_power = normal.inv_cdf(power)
    p_bar = (pa + pb) / 2
    top = z_alpha * math.sqrt(2 * p_bar * (1 - p_bar)) + z_power * math.sqrt(pa * (1 - pa) + pb * (1 - pb))
    return max(2, math.ceil(top * top / (pa - pb) ** 2))


# --------------------------------------------------------------------------- texts (en / es)

TEXT = {
    "en": {
        "clear_improvement": "Clear improvement",
        "worse": "Worse",
        "insufficient": "Not enough evidence",
        "blocked": "Not run (high risk)",
        "no_runs": "No runs",
        "detail_insufficient_small": "Not enough evidence; with N={n} only a very large difference can be shown.",
        "detail_insufficient": "Not enough evidence at N={n}.",
        "detail_improvement": "Fisher p={p:.3f}: the difference is unlikely to be chance.",
        "detail_worse": "Fisher p={p:.3f}: it did worse than the baseline.",
        "need_n": "About {need} runs per arm would be needed to detect the observed difference.",
        "need_n_more": "More than {max} runs per arm would be needed to detect the observed difference.",
        "need_n_none": "No difference in success rate was observed, so there is nothing to size.",
        "cost_note_less": "cost {pct:.0f} % less",
        "cost_note_more": "cost {pct:.0f} % more",
        "cost_note_same": "cost about the same",
        "time_note_less": "{pct:.0f} % faster",
        "time_note_more": "{pct:.0f} % slower",
        "time_note_same": "about the same speed",
        "strength_strong": "evidence: clear, N={n}",
        "strength_weak": "weak evidence, N={n}",
        "rec_install": "Recommendation: install {name}; in this test it went from {b_s}/{b_n} to {c_s}/{c_n}{extra} ({strength}).",
        "rec_inconclusive": "Recommendation: no conclusion yet about {name}; in this test it went from {b_s}/{b_n} to "
        "{c_s}/{c_n}{extra} ({strength}), which is not enough evidence to say it helps. Run more times before deciding.",
        "rec_install_efficiency": "Recommendation: install {name} only if you value efficiency; it passed the same as the baseline "
        "({c_s}/{c_n}){extra} ({strength}).",
        "rec_none": "Recommendation: do not install anything for this task; no candidate beat the baseline in this test "
        "({strength}).",
        "rec_worse": "Recommendation: do not install {name}; in this test it went from {b_s}/{b_n} to {c_s}/{c_n} ({strength}).",
        "rec_nothing_ran": "Recommendation: none; no candidate could be run (see the blocked arms).",
    },
    "es": {
        "clear_improvement": "Mejora clara",
        "worse": "Empeora",
        "insufficient": "Sin evidencia suficiente",
        "blocked": "No se corrió (riesgo alto)",
        "no_runs": "Sin corridas",
        "detail_insufficient_small": "Sin evidencia suficiente; con N={n} hace falta una diferencia muy grande.",
        "detail_insufficient": "Sin evidencia suficiente con N={n}.",
        "detail_improvement": "Fisher p={p:.3f}: es poco probable que la diferencia sea azar.",
        "detail_worse": "Fisher p={p:.3f}: salió peor que el baseline.",
        "need_n": "Harían falta unas {need} corridas por brazo para detectar la diferencia observada.",
        "need_n_more": "Harían falta más de {max} corridas por brazo para detectar la diferencia observada.",
        "need_n_none": "No se observó diferencia en la tasa de éxito, así que no hay nada que dimensionar.",
        "cost_note_less": "costó {pct:.0f} % menos",
        "cost_note_more": "costó {pct:.0f} % más",
        "cost_note_same": "costó casi igual",
        "time_note_less": "{pct:.0f} % más rápido",
        "time_note_more": "{pct:.0f} % más lento",
        "time_note_same": "misma velocidad",
        "strength_strong": "evidencia clara, N={n}",
        "strength_weak": "evidencia débil, N={n}",
        "rec_install": "Recomendación: instala {name}; en esta prueba pasó de {b_s}/{b_n} a {c_s}/{c_n}{extra} ({strength}).",
        "rec_inconclusive": "Recomendación: aún sin conclusión sobre {name}; en esta prueba pasó de {b_s}/{b_n} a "
        "{c_s}/{c_n}{extra} ({strength}), lo que no basta para decir que ayuda. Corre más veces antes de decidir.",
        "rec_install_efficiency": "Recomendación: instala {name} solo si te importa la eficiencia; acertó igual que el baseline "
        "({c_s}/{c_n}){extra} ({strength}).",
        "rec_none": "Recomendación: no instales nada para esta tarea; ningún candidato superó al baseline en esta prueba "
        "({strength}).",
        "rec_worse": "Recomendación: no instales {name}; en esta prueba pasó de {b_s}/{b_n} a {c_s}/{c_n} ({strength}).",
        "rec_nothing_ran": "Recomendación: ninguna; no se pudo correr ningún candidato (revisa los brazos bloqueados).",
    },
}


def text(lang: str, key: str, **kwargs) -> str:
    table = TEXT.get(lang) or TEXT["en"]
    return table[key].format(**kwargs)


# --------------------------------------------------------------------------- analysis


def arm_summary(arm: dict) -> dict:
    """Success counts, Wilson interval and bootstrap summaries for one arm of a result document."""
    runs = arm.get("runs") or []
    n = len(runs)
    successes = sum(1 for r in runs if r.get("success"))
    low, high = wilson_interval(successes, n)
    durations = [float(r["duration_s"]) for r in runs if isinstance(r.get("duration_s"), (int, float))]
    costs = [float(r["cost_usd"]) for r in runs if isinstance(r.get("cost_usd"), (int, float))]
    return {
        "name": arm.get("name"),
        "kind": arm.get("kind"),
        "blocked": bool(arm.get("blocked")),
        "n": n,
        "successes": successes,
        "rate": (successes / n) if n else None,
        "rate_ci": [round(low, 4), round(high, 4)] if n else None,
        "duration": _ci_dict(bootstrap_mean_ci(durations)),
        "cost": _ci_dict(bootstrap_mean_ci(costs)),
        "_durations": durations,
        "_costs": costs,
    }


def _ci_dict(result: tuple[float, float, float] | None) -> dict | None:
    if result is None:
        return None
    return {"mean": result[0], "low": result[1], "high": result[2]}


def _relative_change(candidate: float | None, baseline: float | None) -> float | None:
    if candidate is None or baseline is None or baseline == 0:
        return None
    return (candidate - baseline) / baseline


def compare_to_baseline(candidate: dict, baseline: dict, lang: str = "en") -> dict:
    """Verdict and supporting numbers for one candidate against the baseline (both from ``arm_summary``)."""
    if candidate["blocked"]:
        return {
            "name": candidate["name"],
            "verdict": "blocked",
            "label": text(lang, "blocked"),
            "detail": "",
            "p_value": None,
            "rate_diff": None,
            "need_n": None,
        }
    if candidate["n"] == 0 or baseline["n"] == 0:
        return {
            "name": candidate["name"],
            "verdict": "no_runs",
            "label": text(lang, "no_runs"),
            "detail": "",
            "p_value": None,
            "rate_diff": None,
            "need_n": None,
        }

    n = min(candidate["n"], baseline["n"])
    p_value = fisher_exact_two_sided(candidate["successes"], candidate["n"], baseline["successes"], baseline["n"])
    rate_diff = candidate["rate"] - baseline["rate"]
    if p_value < ALPHA and rate_diff > 0:
        verdict = "clear_improvement"
    elif p_value < ALPHA and rate_diff < 0:
        verdict = "worse"
    else:
        verdict = "insufficient"

    need = required_n_per_arm(candidate["rate"], baseline["rate"], candidate["n"], baseline["n"])
    if rate_diff == 0:
        need_text = text(lang, "need_n_none")
    elif need is not None and need > MAX_N_REPORTED:
        need_text = text(lang, "need_n_more", max=MAX_N_REPORTED)
    elif need is not None:
        need_text = text(lang, "need_n", need=need)
    else:
        need_text = ""

    if verdict == "clear_improvement":
        detail = text(lang, "detail_improvement", p=p_value)
    elif verdict == "worse":
        detail = text(lang, "detail_worse", p=p_value)
    elif n <= 4:
        detail = text(lang, "detail_insufficient_small", n=n)
    else:
        detail = text(lang, "detail_insufficient", n=n)

    duration_diff = bootstrap_diff_ci(candidate["_durations"], baseline["_durations"])
    cost_diff = bootstrap_diff_ci(candidate["_costs"], baseline["_costs"])
    return {
        "name": candidate["name"],
        "verdict": verdict,
        "label": text(lang, verdict),
        "detail": detail,
        "need_n_text": need_text,
        "p_value": p_value,
        "rate_diff": rate_diff,
        "need_n": need,
        "duration_diff": _ci_dict(duration_diff),
        "cost_diff": _ci_dict(cost_diff),
        "duration_change": _relative_change(mean(candidate["_durations"]), mean(baseline["_durations"])),
        "cost_change": _relative_change(mean(candidate["_costs"]), mean(baseline["_costs"])),
    }


def _extra_phrase(comparison: dict, lang: str) -> str:
    """', and cost 20 % less' style tail used in the recommendation line."""
    change = comparison.get("cost_change")
    note = None
    if change is not None:
        if abs(change) < 0.05:
            note = text(lang, "cost_note_same")
        elif change < 0:
            note = text(lang, "cost_note_less", pct=-change * 100)
        else:
            note = text(lang, "cost_note_more", pct=change * 100)
    else:
        change = comparison.get("duration_change")
        if change is not None:
            if abs(change) < 0.05:
                note = text(lang, "time_note_same")
            elif change < 0:
                note = text(lang, "time_note_less", pct=-change * 100)
            else:
                note = text(lang, "time_note_more", pct=change * 100)
    if not note:
        return ""
    return (" y " if lang == "es" else " and ") + note


def recommend(summaries: dict[str, dict], comparisons: list[dict], lang: str = "en") -> dict:
    """Pick one candidate (or none) and write the closing line of the report."""
    baseline = summaries["baseline"]
    runnable = [c for c in comparisons if c["verdict"] not in ("blocked", "no_runs")]
    if not runnable:
        return {"action": "none", "candidate": None, "strength": "none", "text": text(lang, "rec_nothing_ran")}

    def key(c: dict) -> tuple:
        cost = c.get("cost_change")
        return (summaries[c["name"]]["rate"], -(cost if cost is not None else 0.0))

    best = max(runnable, key=key)
    cand = summaries[best["name"]]
    n = min(cand["n"], baseline["n"])
    strong = best["verdict"] in ("clear_improvement", "worse")
    strength = text(lang, "strength_strong" if strong else "strength_weak", n=n)
    numbers = dict(
        name=best["name"],
        b_s=baseline["successes"],
        b_n=baseline["n"],
        c_s=cand["successes"],
        c_n=cand["n"],
        strength=strength,
        extra=_extra_phrase(best, lang),
    )

    rate_diff = cand["rate"] - baseline["rate"]
    cost_ci = best.get("cost_diff")
    cheaper_for_sure = bool(cost_ci and cost_ci["high"] < 0)
    if rate_diff > 0 and best["verdict"] == "insufficient":  # a better number is not yet evidence: do not say "install"
        return {
            "action": "inconclusive",
            "candidate": best["name"],
            "strength": "weak",
            "text": text(lang, "rec_inconclusive", **numbers),
        }
    if rate_diff > 0:
        return {
            "action": "install",
            "candidate": best["name"],
            "strength": "strong" if strong else "weak",
            "text": text(lang, "rec_install", **numbers),
        }
    if rate_diff == 0 and cheaper_for_sure:
        return {
            "action": "optional",
            "candidate": best["name"],
            "strength": "weak",
            "text": text(lang, "rec_install_efficiency", **numbers),
        }
    if rate_diff < 0 and len(runnable) == 1:
        return {
            "action": "none",
            "candidate": best["name"],
            "strength": "strong" if strong else "weak",
            "text": text(lang, "rec_worse", **numbers),
        }
    return {
        "action": "none",
        "candidate": None,
        "strength": "strong" if strong else "weak",
        "text": text(lang, "rec_none", strength=strength),
    }


def analyze(result: dict, lang: str | None = None) -> dict:
    """Full analysis of a ``comparison-result`` document: per-arm summaries, verdicts and the recommendation."""
    lang = lang or result.get("lang") or "en"
    arms = result.get("arms") or []
    summaries = {a["name"]: arm_summary(a) for a in arms}
    if "baseline" not in summaries:
        raise ValueError("the result has no arm named 'baseline'")
    comparisons = [
        compare_to_baseline(summaries[a["name"]], summaries["baseline"], lang) for a in arms if a["name"] != "baseline"
    ]
    recommendation = recommend(summaries, comparisons, lang)
    public = {name: {k: v for k, v in s.items() if not k.startswith("_")} for name, s in summaries.items()}
    return {
        "method": {
            "success_rate": "Wilson score interval, 95 %",
            "duration_and_cost": f"mean with percentile bootstrap, 95 %, {BOOTSTRAP_ITERATIONS} resamples, seed {SEED}",
            "difference": "bootstrap interval of the difference of means; Fisher exact test (two-sided) on success counts",
            "needed_n": "normal approximation, alpha 0.05, power 0.80",
        },
        "arms": public,
        "comparisons": comparisons,
        "recommendation": recommendation,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print the statistical analysis of a comparison result file.")
    parser.add_argument("results", help="results.json written by compare.py")
    parser.add_argument("--lang", choices=sorted(TEXT), default=None)
    args = parser.parse_args(argv)
    with open(args.results, encoding="utf-8") as handle:
        result = json.load(handle)
    json.dump(analyze(result, args.lang), sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
