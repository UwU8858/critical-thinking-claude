import unittest

from tests.helpers import load_script

stats = load_script("stats")


class WilsonTests(unittest.TestCase):
    def assertInterval(self, got, low, high):
        self.assertAlmostEqual(got[0], low, places=3)
        self.assertAlmostEqual(got[1], high, places=3)

    def test_known_values(self):
        self.assertInterval(stats.wilson_interval(3, 3), 0.4385, 1.0)
        self.assertInterval(stats.wilson_interval(0, 3), 0.0, 0.5615)
        self.assertInterval(stats.wilson_interval(1, 3), 0.0615, 0.7923)
        self.assertInterval(stats.wilson_interval(5, 10), 0.2366, 0.7634)

    def test_no_runs_means_nothing_is_known(self):
        self.assertEqual(stats.wilson_interval(0, 0), (0.0, 1.0))

    def test_interval_narrows_with_more_runs(self):
        small = stats.wilson_interval(5, 10)
        large = stats.wilson_interval(50, 100)
        self.assertLess(large[1] - large[0], small[1] - small[0])


class FisherTests(unittest.TestCase):
    def test_known_values(self):
        self.assertAlmostEqual(stats.fisher_exact_two_sided(3, 3, 0, 3), 0.1)
        self.assertAlmostEqual(stats.fisher_exact_two_sided(3, 3, 1, 3), 0.4)
        self.assertAlmostEqual(stats.fisher_exact_two_sided(3, 4, 1, 4), 17 / 35)  # the tea-tasting table
        self.assertAlmostEqual(stats.fisher_exact_two_sided(4, 4, 0, 4), 2 / 70)

    def test_symmetric_and_identical_groups(self):
        self.assertAlmostEqual(stats.fisher_exact_two_sided(1, 3, 3, 3), stats.fisher_exact_two_sided(3, 3, 1, 3))
        self.assertAlmostEqual(stats.fisher_exact_two_sided(2, 5, 2, 5), 1.0)

    def test_with_three_runs_nothing_can_reach_significance(self):
        best = min(stats.fisher_exact_two_sided(a, 3, b, 3) for a in range(4) for b in range(4))
        self.assertGreater(best, 0.05)


class BootstrapTests(unittest.TestCase):
    def test_deterministic_with_fixed_seed(self):
        values = [float(v) for v in range(1, 13)]
        self.assertEqual(stats.bootstrap_mean_ci(values), stats.bootstrap_mean_ci(values))
        self.assertNotEqual(
            stats.bootstrap_mean_ci(values, iterations=40, seed=1), stats.bootstrap_mean_ci(values, iterations=40, seed=2)
        )

    def test_known_interval_for_a_fixed_sample(self):
        mean, low, high = stats.bootstrap_mean_ci([1.0, 2.0, 3.0, 4.0, 5.0])
        self.assertEqual(mean, 3.0)
        self.assertAlmostEqual(low, 1.8)
        self.assertAlmostEqual(high, 4.2)

    def test_constant_sample_has_zero_width_and_empty_sample_is_none(self):
        self.assertEqual(stats.bootstrap_mean_ci([7.0, 7.0, 7.0]), (7.0, 7.0, 7.0))
        self.assertIsNone(stats.bootstrap_mean_ci([]))
        self.assertIsNone(stats.bootstrap_diff_ci([1.0], []))

    def test_difference_interval_separates_clearly_different_samples(self):
        diff, low, high = stats.bootstrap_diff_ci([1.0, 1.1, 0.9, 1.0], [2.0, 2.1, 1.9, 2.0])
        self.assertAlmostEqual(diff, -1.0)
        self.assertLess(high, 0)

    def test_difference_interval_straddles_zero_for_overlapping_samples(self):
        _, low, high = stats.bootstrap_diff_ci([1.0, 3.0, 2.0], [2.0, 1.0, 3.0])
        self.assertLess(low, 0)
        self.assertGreater(high, 0)


class SampleSizeTests(unittest.TestCase):
    def test_no_difference_means_nothing_to_size(self):
        self.assertIsNone(stats.required_n_per_arm(0.5, 0.5, 3, 3))

    def test_bigger_gaps_need_fewer_runs(self):
        self.assertLess(stats.required_n_per_arm(1.0, 0.0, 3, 3), stats.required_n_per_arm(0.7, 0.5, 3, 3))

    def test_perfect_scores_do_not_blow_up(self):
        self.assertEqual(stats.required_n_per_arm(1.0, 1 / 3, 3, 3), 14)


def make_result(baseline, candidate, blocked=False, candidate_costs=None):
    def runs(successes, n, costs):
        return [
            {"rep": i + 1, "success": i < successes, "duration_s": 10.0 + i, "cost_usd": costs[i % len(costs)]} for i in range(n)
        ]

    return {
        "arms": [
            {"name": "baseline", "kind": "baseline", "blocked": False, "runs": runs(*baseline, [0.10])},
            {
                "name": "helper",
                "kind": "skill",
                "blocked": blocked,
                "runs": [] if blocked else runs(*candidate, candidate_costs or [0.08]),
            },
        ]
    }


class VerdictTests(unittest.TestCase):
    def verdict(self, baseline, candidate, **kwargs):
        analysis = stats.analyze(make_result(baseline, candidate, **kwargs))
        return analysis["comparisons"][0], analysis

    def test_three_runs_is_never_conclusive_and_says_so(self):
        comparison, analysis = self.verdict((1, 3), (3, 3))
        self.assertEqual(comparison["verdict"], "insufficient")
        self.assertIn("N=3", comparison["detail"])
        self.assertEqual(comparison["need_n"], 14)
        self.assertIn("14", comparison["need_n_text"])
        self.assertIn("1/3 to 3/3", analysis["recommendation"]["text"])
        self.assertIn("weak evidence, N=3", analysis["recommendation"]["text"])
        self.assertIn("20 % less", analysis["recommendation"]["text"])

    def test_not_enough_evidence_never_says_install(self):
        _, analysis = self.verdict((1, 3), (3, 3))
        rec = analysis["recommendation"]
        self.assertEqual((rec["action"], rec["strength"]), ("inconclusive", "weak"))
        self.assertNotIn("install", rec["text"].replace("not enough evidence to say it helps", ""))
        self.assertIn("no conclusion", rec["text"])
        es = stats.analyze(make_result((1, 3), (3, 3)), "es")["recommendation"]["text"]
        self.assertNotIn("instala", es)

    def test_clear_improvement_with_enough_runs(self):
        comparison, analysis = self.verdict((1, 10), (10, 10))
        self.assertEqual(comparison["verdict"], "clear_improvement")
        self.assertEqual(analysis["recommendation"]["strength"], "strong")

    def test_worse(self):
        comparison, analysis = self.verdict((10, 10), (1, 10))
        self.assertEqual(comparison["verdict"], "worse")
        self.assertEqual(analysis["recommendation"]["action"], "none")
        self.assertIn("do not install", analysis["recommendation"]["text"])

    def test_same_success_rate_is_not_a_reason_to_install(self):
        comparison, analysis = self.verdict((3, 3), (3, 3), candidate_costs=[0.08, 0.13, 0.10])
        self.assertEqual(comparison["verdict"], "insufficient")
        self.assertEqual(analysis["recommendation"]["action"], "none")

    def test_same_success_rate_but_surely_cheaper_is_only_optional(self):
        _, analysis = self.verdict((5, 5), (5, 5))  # costs are constant, so the saving is certain
        self.assertEqual(analysis["recommendation"]["action"], "optional")

    def test_cheaper_is_not_claimed_with_fewer_than_five_runs(self):
        """Bug: with 1 to 3 runs the interval of the cost difference is almost a point, so two arms that were in
        fact the same came out "surely cheaper" far too often (46 % of simulated trials with N=1)."""
        for n in (1, 2, 3, 4):
            _, analysis = self.verdict((n, n), (n, n))
            self.assertEqual(analysis["recommendation"]["action"], "none", n)
            self.assertNotIn("for efficiency", analysis["recommendation"]["text"].lower(), n)

    def test_identical_arms_are_rarely_called_cheaper(self):
        """A fast version of the 2 000-trial simulation: both arms draw their cost from the same distribution."""
        import random

        rng = random.Random(7)
        for n, limit in ((1, 0), (2, 0), (5, 9)):
            optional = 0
            for _ in range(60):
                result = make_result((n, n), (n, n))
                for arm in result["arms"]:
                    for run in arm["runs"]:
                        run["cost_usd"] = rng.lognormvariate(-3, 0.4)
                optional += stats.analyze(result)["recommendation"]["action"] == "optional"
            self.assertLessEqual(optional, limit, f"N={n}: {optional} of 60 identical trials were called cheaper")

    def test_weak_evidence_never_says_do_not_install(self):
        """Bug: "do not install anything" was printed with N=1, where the test cannot tell anything apart."""
        for lang, phrase in (("en", "do not install"), ("es", "no instales")):
            analysis = stats.analyze(make_result((0, 1), (0, 1)), lang)
            self.assertEqual(analysis["recommendation"]["action"], "none")
            self.assertNotIn(phrase, analysis["recommendation"]["text"].lower())

    def test_blocked_candidate(self):
        comparison, analysis = self.verdict((1, 3), (0, 0), blocked=True)
        self.assertEqual(comparison["verdict"], "blocked")
        self.assertEqual(analysis["recommendation"]["action"], "none")

    def test_spanish_texts(self):
        analysis = stats.analyze(make_result((1, 3), (3, 3)), "es")
        self.assertEqual(analysis["comparisons"][0]["label"], "Sin evidencia suficiente")
        self.assertIn("con N=3 hace falta una diferencia muy grande", analysis["comparisons"][0]["detail"])
        self.assertTrue(analysis["recommendation"]["text"].startswith("Recomendación: aún sin conclusión sobre helper"))

    def test_missing_baseline_is_an_error(self):
        with self.assertRaises(ValueError):
            stats.analyze({"arms": [{"name": "x", "runs": []}]})


class ErrorRunTests(unittest.TestCase):
    """Runs in which Claude itself did not work measured nothing."""

    def failing(self, result, arm, kind="infrastructure", error="claude exited with code 1: Not logged in"):
        for run in result["arms"][arm]["runs"]:
            run.update(success=False, error=error, error_kind=kind, cost_usd=None)

    def test_every_run_failed_to_start_is_not_measured(self):
        result = make_result((0, 3), (0, 3))
        self.failing(result, 0)
        self.failing(result, 1)
        analysis = stats.analyze(result)
        self.assertEqual(analysis["comparisons"][0]["verdict"], "not_measured")
        self.assertEqual(analysis["recommendation"]["action"], "not_measured")
        self.assertIn("Not logged in", analysis["recommendation"]["text"])
        self.assertNotIn("install", analysis["recommendation"]["text"].lower())
        self.assertEqual(analysis["arms"]["baseline"]["n"], 0)
        self.assertEqual(analysis["errors"]["count"], 6)

    def test_a_candidate_that_never_ran_is_not_called_worse(self):
        """Bug: 3/3 for the baseline against three API errors of the candidate read as "the candidate is worse"."""
        result = make_result((3, 3), (0, 3))
        self.failing(result, 1)
        analysis = stats.analyze(result)
        self.assertEqual(analysis["comparisons"][0]["verdict"], "not_measured")
        self.assertEqual(analysis["recommendation"]["action"], "not_measured")

    def test_a_baseline_that_never_ran_does_not_make_the_candidate_look_better(self):
        result = make_result((0, 10), (10, 10))
        self.failing(result, 0)
        analysis = stats.analyze(result)
        self.assertEqual(analysis["comparisons"][0]["verdict"], "not_measured")
        self.assertNotEqual(analysis["recommendation"]["action"], "install")

    def test_some_error_runs_are_left_out_of_the_counts(self):
        result = make_result((1, 4), (4, 4))
        result["arms"][0]["runs"][3].update(success=False, error="claude exited with code 1: boom", error_kind="infrastructure")
        analysis = stats.analyze(result)
        self.assertEqual((analysis["arms"]["baseline"]["n"], analysis["arms"]["baseline"]["errors"]), (3, 1))
        self.assertEqual(analysis["errors"]["count"], 1)
        self.assertIn("1 of 8", analysis["errors"]["note"])

    def test_a_timeout_counts_as_a_failed_attempt(self):
        result = make_result((3, 3), (0, 3))
        result["arms"][1]["runs"][0].update(error="claude timed out", error_kind="limit")
        analysis = stats.analyze(result)
        self.assertEqual(analysis["arms"]["helper"]["n"], 3)
        self.assertEqual(analysis["errors"]["count"], 0)

    def test_an_arm_where_every_run_timed_out_is_not_measured(self):
        result = make_result((3, 3), (0, 3))
        self.failing(result, 1, kind="limit", error="claude timed out")
        self.assertEqual(stats.analyze(result)["comparisons"][0]["verdict"], "not_measured")

    def test_results_from_before_the_error_kind_field(self):
        result = make_result((0, 2), (0, 2))
        for arm in result["arms"]:
            for run in arm["runs"]:
                run["error"] = "claude exited with code 1: no login"
        self.assertEqual(stats.analyze(result, "es")["recommendation"]["action"], "not_measured")
        self.assertIn("no se pudo medir", stats.analyze(result, "es")["recommendation"]["text"])


if __name__ == "__main__":
    unittest.main()
