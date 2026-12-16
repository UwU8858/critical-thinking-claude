import io
import json
import unittest
from collections import Counter
from contextlib import redirect_stdout
from unittest import mock

from tests.helpers import ROOT, load_script

classify = load_script("classify")
journal = load_script("journal")
ev = load_script("eval_categorize")

# F1 per category on the test split of the classifier that shipped in 0.3.1 (measured once, before the rewrite).
BASELINE_TEST_F1 = {
    "backend-api": 0.643,
    "data": 0.545,
    "debugging": 0.444,
    "devops": 0.667,
    "docs": 0.625,
    "frontend": 0.621,
    "git": 0.778,
    "other": 0.361,
    "refactor": 0.222,
    "research": 0.714,
    "security": 0.400,
    "testing": 0.864,
}
BASELINE_TEST_MACRO = 0.430


class NormalizeTests(unittest.TestCase):
    def test_accents_and_case_are_removed(self):
        self.assertEqual(classify.normalize("DISEÑA la PÁGINA, canción"), "disena la pagina, cancion")
        self.assertEqual(classify.normalize("über"), "uber")

    def test_tokens(self):
        self.assertEqual(
            classify.tokens("Fix the front-end, e-mail & node.js (v2)!"),
            ["fix", "the", "front", "end", "e", "mail", "node.js", "v2"],
        )
        self.assertEqual(classify.tokens("C++ y C# 404."), ["c++", "y", "c#", "404"])
        self.assertEqual(classify.tokens(""), [])

    def test_very_long_text_is_cut(self):
        self.assertLessEqual(len(classify.tokens("a " * 100_000)), classify.MAX_TEXT)


class SpanishTests(unittest.TestCase):
    def cats(self, text):
        return classify.categorize(text)

    def test_the_motivating_examples(self):
        self.assertIn("frontend", self.cats("arréglame la página"))
        self.assertEqual(self.cats("despliega el servicio"), ["devops"])
        self.assertIn("frontend", self.cats("Arreglame la pagina"))

    def test_accents_do_not_matter(self):
        for a, b in (
            ("Diseña una página de inicio", "Disena una pagina de inicio"),
            ("¿Cómo pruebo esta función con unittest?", "Como pruebo esta funcion con unittest"),
            ("Revisa la seguridad del código", "revisa la seguridad del codigo"),
        ):
            self.assertEqual(self.cats(a), self.cats(b), a)

    def test_case_and_punctuation_do_not_matter(self):
        self.assertEqual(self.cats("DESPLIEGA EL SERVICIO!!!"), self.cats("despliega el servicio"))

    def test_stems_cover_conjugations(self):
        for text in ("depura esto", "depurar el código", "debugging session", "debuggeando el login"):
            self.assertIn("debugging", self.cats(text), text)
        for text in ("refactoriza la clase", "refactorizar el módulo", "refactoring plan"):
            self.assertIn("refactor", self.cats(text), text)
        for text in ("despliega", "desplegar a producción", "deployment pipeline", "redeploy"):
            self.assertIn("devops", self.cats(text), text)

    def test_two_word_phrases(self):
        self.assertIn("backend-api", self.cats("modela la base de datos"))
        self.assertIn("git", self.cats("abre un pull request"))
        self.assertIn("frontend", self.cats("una landing page para mi negocio"))
        self.assertIn("security", self.cats("hazlo con threat model"))
        self.assertIn("devops", self.cats("usa github actions"))
        self.assertIn("docs", self.cats("necesito un manual de usuario"))

    def test_short_requests(self):
        self.assertEqual(self.cats("ya jala?"), ["debugging"])
        self.assertEqual(self.cats("ya funciona?"), ["debugging"])
        self.assertEqual(self.cats("gracias"), ["other"])
        self.assertEqual(self.cats("ok"), ["other"])
        self.assertEqual(self.cats("sí"), ["other"])

    def test_spanglish_and_typos(self):
        self.assertIn("testing", self.cats("necesito mockear el api en los tests, how?"))
        self.assertIn("testing", self.cats("pruevas para el modulo de login"))
        self.assertIn("scraping", self.cats("haz un scrapper de precios"))
        self.assertIn("debugging", self.cats("el app se crashea al abrir"))

    def test_new_categories(self):
        self.assertEqual(self.cats("resume este pdf de 40 páginas"), ["documents"])
        self.assertIn("documents", self.cats("hazme un ppt de 5 slides"))
        self.assertIn("email", self.cats("redacta un correo para mi jefe"))
        self.assertIn("email", self.cats("reply to this e-mail"))
        self.assertIn("marketing-copy", self.cats("dame ideas de hashtags para instagram"))
        self.assertIn("scraping", self.cats("scrape the product listings"))

    def test_english(self):
        self.assertEqual(self.cats("write unit tests for the parser"), ["testing"])
        self.assertEqual(self.cats("rebase my branch onto main"), ["git"])
        self.assertIn("backend-api", self.cats("add a GraphQL resolver"))
        self.assertEqual(self.cats("what is the capital of Australia"), ["other"])


class TrapTests(unittest.TestCase):
    def cats(self, text):
        return classify.categorize(text)

    def test_prueba_is_not_always_testing(self):
        for text in (
            "prueba esta idea con mi socio",
            "hazme una prueba de inglés",
            "quiero una prueba gratis",
            "haz una prueba de concepto sobre abrir una tienda",
            "ponme a prueba con preguntas",
            "test my knowledge of capitals",
            "prueba de sonido, ¿me escuchas?",
            "prueba esto: hola",
        ):
            self.assertNotIn("testing", self.cats(text), text)
        self.assertIn("testing", self.cats("agrega pruebas al servicio"))
        self.assertIn("testing", self.cats("necesito un test para esto"))

    def test_page_number_is_not_frontend(self):
        for text in ("la página 3 del PDF", "ve a la página 3 del libro", "extrae la página 12", "see page 4 of the book"):
            self.assertNotIn("frontend", self.cats(text), text)
        self.assertEqual(self.cats("la página 3 del PDF"), ["documents"])
        self.assertIn("frontend", self.cats("la página de inicio se ve fea"))

    def test_merge_pdfs_is_not_git(self):
        self.assertNotIn("git", self.cats("merge these three PDFs into one"))
        self.assertIn("git", self.cats("merge the branch into main"))

    def test_copy_paste_is_not_marketing(self):
        self.assertNotIn("marketing-copy", self.cats("this module has copy pasted blocks"))
        self.assertIn("marketing-copy", self.cats("write the copy for the landing page"))

    def test_helm_chart_is_not_data(self):
        self.assertNotIn("data", self.cats("escribe un helm chart"))
        self.assertIn("data", self.cats("haz un chart de barras"))

    def test_a_test_server_is_not_testing(self):
        self.assertNotIn("testing", self.cats("falla en el servidor de pruebas, hay un deadlock"))

    def test_one_weak_word_is_not_enough(self):
        for text in ("el menú", "mi cliente", "una tabla", "el servidor", "ayuda", "una funcion"):
            self.assertEqual(self.cats(text), ["other"], text)

    def test_two_weak_words_are_enough(self):
        self.assertIn("frontend", self.cats("el botón no se alinea"))
        self.assertGreaterEqual(classify.scores("el botón no se alinea")["frontend"], classify.THRESHOLD)

    def test_an_exclusion_hides_only_its_own_category(self):
        self.assertEqual(classify.categorize("prueba esta idea y despliega el servicio"), ["devops"])

    def test_negative_words_lower_the_score(self):
        self.assertGreaterEqual(classify.scores("diseña la página")["frontend"], 1.0)
        self.assertNotIn("frontend", classify.categorize("la página del pdf"))

    def test_overlapping_rules_count_once(self):
        # "audit" matches both "audit" and "audit*": still one weak hit, not two
        self.assertEqual(classify.scores("audit")["security"], classify.WEAK_WEIGHT)


class BehaviourTests(unittest.TestCase):
    def test_empty_and_odd_input(self):
        for value in ("", "   ", None, 5, [], {"a": 1}):
            self.assertEqual(classify.categorize(value), ["other"])
        self.assertEqual(classify.categorize("🙂🙂🙂"), ["other"])

    def test_at_most_three_categories_strongest_first(self):
        text = "escribe pruebas, haz commit, despliega, revisa seguridad, documenta el readme y refactoriza"
        cats = classify.categorize(text)
        self.assertEqual(len(cats), classify.MAX_CATEGORIES)
        scores = classify.scores(text)
        self.assertEqual(cats, sorted(cats, key=lambda c: (-scores[c], c)))

    def test_deterministic(self):
        text = "despliega la landing page y escribe pruebas"
        self.assertEqual({tuple(classify.categorize(text)) for _ in range(20)}, {tuple(classify.categorize(text))})

    def test_other_is_never_mixed_with_a_category(self):
        for text in ("hola", "arregla el bug", "dame una receta"):
            cats = classify.categorize(text)
            self.assertTrue(cats == ["other"] or "other" not in cats)

    def test_simulating_users_to_test_a_tool_is_user_research_not_debugging(self):
        """Regression: this request was classified as debugging and testing, so the search found nothing useful."""
        text = "simular usuarios con agentes para probar mi herramienta y encontrar errores"
        self.assertEqual(classify.categorize(text), ["user-research"])
        self.assertEqual(
            classify.categorize("simulate many users with different habits to find bugs in my tool"), ["user-research"]
        )
        self.assertEqual(classify.search_terms(["user-research"]), ["user research", "usability testing"])
        self.assertEqual(
            set(classify.SEARCH_TERMS["user-research"]),
            {
                "user research",
                "usability testing",
                "simulated users",
                "user personas",
                "focus group",
                "user simulation",
                "ux research",
            },
        )
        self.assertEqual(classify.categorize("write unit tests for the parser"), ["testing"])  # still testing

    def test_the_new_categories_are_detected(self):
        cases = {
            "mobile": "crea una app móvil con Expo",
            "ai-llm": "build a RAG chatbot with embeddings",
            "media": "edit this video and add subtitles",
            "translation": "translate the site to French",
        }
        for category, text in cases.items():
            self.assertIn(category, classify.categorize(text), text)

    def test_redaction_markers_do_not_count_as_words(self):
        """Bug: the journal stores redacted text, and the marker [EMAIL] was classified as the email category."""
        for text in (
            "mi contacto es [EMAIL] y nada mas",
            "token [REDACTED_KEY] y [REDACTED_SECRET]",
            "usa [REDACTED_JWT] [REDACTED]",
        ):
            self.assertEqual(classify.categorize(text), ["other"], text)
        self.assertIn("email", classify.categorize("redacta un correo para el cliente [EMAIL]"))

    def test_every_category_has_suggestion_terms_and_rules(self):
        for name in classify.SUGGESTIONS:
            self.assertIn(name, classify.SEARCH_TERMS)
            self.assertGreaterEqual(len(classify.SEARCH_TERMS[name]), 3)
            self.assertTrue(classify.STRONG.get(name), name)
            self.assertTrue(classify.WEAK.get(name), name)
            for term in classify.SEARCH_TERMS[name]:
                self.assertTrue(term.isascii(), term)  # GitHub search terms are English, no accents
        self.assertEqual(classify.CATEGORY_NAMES[-1], "other")
        self.assertEqual(len(classify.SUGGESTIONS), 20)
        for name in (
            "documents",
            "email",
            "marketing-copy",
            "scraping",
            "mobile",
            "ai-llm",
            "media",
            "translation",
            "user-research",
        ):
            self.assertIn(name, classify.SUGGESTIONS)

    def test_rules_are_written_without_accents_or_capitals(self):
        for table in (classify.STRONG, classify.WEAK):
            for name, text in table.items():
                self.assertEqual(text, classify.normalize(text), name)
        for table in classify.EXCLUDE.values():
            for phrase in table:
                self.assertEqual(phrase, classify.normalize(phrase))

    def test_search_terms(self):
        self.assertEqual(classify.search_terms(["testing"]), ["testing", "unit tests"])
        self.assertEqual(
            classify.search_terms(["devops", "frontend"]), ["devops", "ci cd deployment", "frontend design", "frontend"]
        )
        self.assertEqual(classify.search_terms(["other"]), [])
        self.assertEqual(classify.search_terms([]), [])
        self.assertEqual(len(classify.search_terms(["testing", "git", "docs", "data"], limit=3)), 3)
        self.assertEqual(len(set(classify.search_terms(["testing", "testing"]))), 2)


class TerseEngineerTests(unittest.TestCase):
    CASES = [
        ("ValueError: invalid literal for int() en parser.py, antes andaba", "debugging"),
        ("la pagina va lentisima con muchos datos", "debugging"),
        ("lock down the api, add cors and rate limit per ip", "security"),
        ("pasa el modulo de js a typescript, mismo comportamiento", "refactor"),
        ("como se dice 'saldo disponible' en ingles", "translation"),
        ("traduceme esta carta al frances", "translation"),
        ("armame una encuesta para ver por que dejan la app", "user-research"),
        ("write an interview script for nurses about shift handover", "user-research"),
        ("add a CONTRIBUTING.md for new devs", "docs"),
        ("dockerize this django app, multi-stage", "devops"),
    ]
    JOKES = ["my dog's name is Kubernetes lol, need dog park ideas", "tips to git gud at chess", "debug my life, i never sleep"]

    def test_new_vocabulary(self):
        for text, expected in self.CASES:
            with self.subTest(text=text):
                self.assertIn(expected, classify.categorize(text))

    def test_non_software_jokes_are_other(self):
        for text in self.JOKES:
            with self.subTest(text=text):
                self.assertEqual(classify.categorize(text), ["other"])


class JournalIntegrationTests(unittest.TestCase):
    def test_journal_categorize_uses_the_new_classifier(self):
        self.assertEqual(journal.categorize("despliega el servicio"), ["devops"])
        self.assertEqual(journal.categorize("hello"), ["other"])

    def test_categories_table_keeps_its_old_shape(self):
        for _name, (keywords, suggestion) in journal.CATEGORIES.items():
            self.assertIsInstance(keywords, set)
            self.assertTrue(suggestion.startswith("a"))
        self.assertIn("documents", journal.CATEGORIES)

    def test_old_journal_entries_are_categorized_on_read(self):
        entries = [{"type": "prompt", "ts": "2026-01-01T00:00:00Z", "text": "fix the failing test", "v": 1, "project": "p"}] * 4
        summary = journal.summarize(entries)
        self.assertEqual(summary["schema_version"], 1)
        types = {t["category"] for t in summary["task_types"]}
        self.assertTrue({"debugging", "testing"} & types)

    def test_gaps_carry_search_terms(self):
        entries = [
            {
                "type": "prompt",
                "ts": "2026-01-01T00:00:00Z",
                "text": "escribe pruebas para esto",
                "v": 1,
                "project": "p",
                "session": f"s{i}",
            }
            for i in range(4)
        ]
        gap = journal.summarize(entries)["gaps"][0]
        self.assertEqual(gap["category"], "testing")
        self.assertEqual(gap["search_terms"], ["testing", "unit tests"])

    def test_classify_command(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = journal.main(["classify", "arréglame", "la", "página", "y", "despliega"])
        data = json.loads(out.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(set(data["categories"]), {"frontend", "devops"})
        self.assertIn("frontend", data["search_terms"])
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO("gracias")), redirect_stdout(out):
            journal.main(["classify"])
        self.assertEqual(
            json.loads(out.getvalue()),
            {"schema_version": 1, "kind": "task-category", "categories": ["other"], "search_terms": []},
        )


class DatasetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = ev.load_dataset()

    def test_size_and_fields(self):
        self.assertGreaterEqual(len(self.rows), 400)
        ids = [r["id"] for r in self.rows]
        self.assertEqual(len(ids), len(set(ids)))
        texts = [r["text"] for r in self.rows]
        self.assertEqual(len(texts), len(set(texts)))
        for row in self.rows:
            self.assertTrue(row["text"].strip())
            self.assertIn(row["split"], ("dev", "test", "external"))
            self.assertTrue(row["categories"])
            for cat in row["categories"]:
                self.assertIn(cat, classify.CATEGORY_NAMES)
            if "other" in row["categories"]:
                self.assertEqual(row["categories"], ["other"])

    def test_split_is_sixty_forty_and_every_category_is_in_both(self):
        counts = Counter(r["split"] for r in self.rows)
        share = counts["dev"] / len(self.rows)
        self.assertTrue(0.57 <= share <= 0.63, share)
        for name in classify.CATEGORY_NAMES:
            for split in ("dev", "test"):
                self.assertTrue(any(name in r["categories"] and r["split"] == split for r in self.rows), (name, split))

    def test_it_mixes_languages_and_styles(self):
        texts = [r["text"] for r in self.rows]
        self.assertGreaterEqual(sum(1 for t in texts if any(ch in t for ch in "áéíóúñ¿")), 50)  # with accents
        self.assertGreaterEqual(
            sum(1 for t in texts if t.isascii() and any(w in t.lower() for w in (" el ", " la ", " de "))), 15
        )  # Spanish without
        self.assertGreaterEqual(
            sum(1 for t in texts if t.isascii() and any(w in t.lower() for w in (" the ", " for ", " to "))), 50
        )  # English
        self.assertGreaterEqual(sum(1 for t in texts if len(t) <= 14), 5)  # very short
        self.assertGreaterEqual(sum(1 for t in texts if len(t) >= 200), 10)  # long

    def test_it_contains_no_real_data(self):
        blob = "\n".join(r["text"] for r in self.rows).lower()
        for needle in ("@gmail", "@hotmail", "http://", "https://", "www.", "password=", "sk-"):
            self.assertNotIn(needle, blob)

    def test_the_traps_are_in_the_dataset(self):
        by_text = {r["text"]: r for r in self.rows}
        self.assertEqual(by_text["prueba esta idea con mi socio y dime qué piensa"]["categories"], ["other"])
        self.assertNotIn("frontend", by_text["la página 3 del PDF tiene una tabla, pásala a excel"]["categories"])


class QualityTests(unittest.TestCase):
    """The numbers promised in the README. If a rule change breaks them, the change is wrong."""

    @classmethod
    def setUpClass(cls):
        rows = ev.load_dataset()
        cls.dev = ev.evaluate([r for r in rows if r["split"] == "dev"], classify.categorize)
        cls.test = ev.evaluate([r for r in rows if r["split"] == "test"], classify.categorize)

    def test_macro_f1_is_at_least_085_on_test(self):
        self.assertGreaterEqual(self.test["macro_f1"], 0.85)
        self.assertGreaterEqual(self.dev["macro_f1"], 0.85)

    def test_it_beats_the_old_classifier_by_a_wide_margin(self):
        self.assertGreater(self.test["macro_f1"], BASELINE_TEST_MACRO + 0.4)

    def test_no_category_got_worse_than_before(self):
        for cat, before in BASELINE_TEST_F1.items():
            self.assertGreaterEqual(self.test["per_category"][cat]["f1"], before, cat)

    def test_every_category_is_decent_on_test(self):
        for cat, m in self.test["per_category"].items():
            self.assertGreaterEqual(m["f1"], 0.75, (cat, m))
            self.assertGreaterEqual(m["recall"], 0.7, (cat, m))


class EvalScriptTests(unittest.TestCase):
    def test_metrics_are_computed_correctly(self):
        rows = [
            {"id": 1, "text": "a", "categories": ["x"]},
            {"id": 2, "text": "b", "categories": ["x", "y"]},
            {"id": 3, "text": "c", "categories": ["y"]},
        ]
        answers = {"a": ["x"], "b": ["x"], "c": ["x"]}
        result = ev.evaluate(rows, lambda text: answers[text])
        x, y = result["per_category"]["x"], result["per_category"]["y"]
        self.assertEqual((x["tp"], x["fp"], x["fn"]), (2, 1, 0))
        self.assertEqual((y["tp"], y["fp"], y["fn"]), (0, 0, 2))
        self.assertAlmostEqual(x["precision"], 0.667, places=3)
        self.assertEqual((x["recall"], y["f1"]), (1.0, 0.0))
        self.assertAlmostEqual(result["macro_f1"], round((0.8 + 0.0) / 2, 3), places=3)
        self.assertEqual(len(result["errors"]), 2)
        self.assertEqual(result["exact_match"], round(1 / 3, 3))

    def test_cli_json_and_table(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(ev.main(["--json"]), 0)
        data = json.loads(out.getvalue())
        self.assertEqual(set(data["splits"]), {"dev", "test", "external"})
        self.assertNotIn("errors", data["splits"]["test"])
        self.assertNotIn("errors", data["splits"]["external"])
        self.assertGreaterEqual(data["splits"]["test"]["macro_f1"], 0.85)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(ev.main(["--split", "test"]), 0)
        self.assertIn("macro F1", out.getvalue())
        self.assertIn("backend-api", out.getvalue())

    def test_min_f1_fails_below_the_minimum(self):
        with redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(ev.main(["--split", "test", "--min-f1", "0.5"]), 0)
            self.assertEqual(ev.main(["--split", "test", "--min-f1", "1.01"]), 1)

    def test_external_split_comes_from_other_writers(self):
        """The external split was written by someone who never saw the rules, so it is a fair check."""
        external = [r for r in self.rows if r["split"] == "external"] if hasattr(self, "rows") else []
        rows = external or [r for r in ev.load_dataset() if r["split"] == "external"]
        self.assertGreaterEqual(len(rows), 100)
        self.assertTrue(all(r.get("source", "").startswith("external") for r in rows))

    def test_errors_are_only_listed_for_dev(self):
        with mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(ev.main(["--split", "test", "--errors"]), 2)
            self.assertEqual(ev.main(["--split", "external", "--errors"]), 2)
            self.assertEqual(ev.main(["--errors"]), 2)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(ev.main(["--split", "dev", "--errors"]), 0)

    def test_the_old_classifier_can_be_measured(self):
        old = ev.load_categorizer(str(ROOT / "tests" / "fixtures" / "journal_0_3_1_categorize.py"))
        self.assertEqual(old("write tests"), ["testing"])
        self.assertEqual(old("despliega el servicio"), ["other"])  # the very case that motivated the rewrite


if __name__ == "__main__":
    unittest.main()


class SourceTests(unittest.TestCase):
    def test_rule_tables_have_no_repeated_keys(self):
        """Bug (0.6.0 draft): ``NEGATIVE`` listed "documents" and "data" twice, so the first lists were silently lost."""
        import ast

        tree = ast.parse((ROOT / "scripts" / "classify.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                keys = [k.value for k in node.keys if isinstance(k, ast.Constant)]
                repeated = sorted({k for k in keys if keys.count(k) > 1})
                self.assertEqual(repeated, [], f"repeated keys at line {node.lineno}")
