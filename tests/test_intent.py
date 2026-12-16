import json
import unittest

from tests.helpers import load_script

intent = load_script("intent")
catalog = load_script("catalog")


class IntentTests(unittest.TestCase):
    def test_technologies_are_found_in_either_language(self):
        self.assertEqual(intent.technologies("add Playwright tests to the Next.js app"), ["playwright", "nextjs"])
        self.assertIn("mercado libre", intent.technologies("precios de Mercado Libre en un Excel"))

    def test_spanish_words_become_english_search_words(self):
        words = intent.content_words("quiero extraer los precios de la tienda")
        self.assertIn("prices", words)
        self.assertTrue(all(w.isascii() for w in words))

    def test_generic_actions_and_filler_are_not_search_words(self):
        found = " ".join(intent.phrases("please write me a script for my project that renames photos", []))
        for generic in ("write", "script", "project"):
            self.assertNotIn(generic, found.split())
        self.assertIn("photos", found)

    def test_english_words_with_spanish_looking_endings_are_kept(self):
        """Bug: words ending in -er, -os or -ar were dropped as Spanish (parser, server, photos)."""
        words = intent.content_words("write a parser for server logs and rename the photos")
        for word in ("parser", "server", "photos"):
            self.assertIn(word, words)

    def test_phrases_put_the_technology_with_the_job(self):
        self.assertEqual(intent.phrases("add end-to-end tests with Cypress")[0].split()[0], "cypress")

    def test_a_request_with_no_category_still_gives_phrases(self):
        self.assertTrue(intent.phrases("monitor competitor prices on an online marketplace"))

    def test_small_talk_gives_nothing_to_search(self):
        self.assertEqual(intent.phrases("gracias"), [])
        self.assertEqual(intent.phrases(""), [])

    def test_describe_is_json(self):
        data = json.loads(json.dumps(intent.describe("traduce los subtítulos del video")))
        self.assertEqual(set(data), {"technologies", "words", "phrases"})


class CatalogTests(unittest.TestCase):
    ENTRIES = [
        {"id": "m:pdf", "name": "pdf", "description": "Read, fill and merge PDF files", "keywords": ["documents"]},
        {"id": "m:slack", "name": "slack", "description": "Post messages to Slack", "keywords": []},
    ]

    def test_shipped_catalog_is_valid(self):
        data = catalog.load()
        self.assertEqual(data["schema_version"], 1)
        self.assertGreater(len(data["entries"]), 100)
        ids = [e["id"] for e in data["entries"]]
        self.assertEqual(len(ids), len(set(ids)))
        for entry in data["entries"]:
            self.assertTrue(entry["description"], entry["id"])
            self.assertTrue(entry["install"].startswith("/plugin install "), entry["id"])
        self.assertTrue(catalog.version())

    def test_candidates_share_a_word_or_a_stem(self):
        self.assertEqual([e["id"] for e in catalog.candidates(["pdf tables"], self.ENTRIES)], ["m:pdf"])
        self.assertEqual([e["id"] for e in catalog.candidates(["messaging"], self.ENTRIES)], ["m:slack"])
        self.assertEqual(catalog.candidates(["kubernetes"], self.ENTRIES), [])

    def test_as_repo_has_the_fields_relevance_reads(self):
        repo = catalog.as_repo(self.ENTRIES[0])
        self.assertEqual(repo["full_name"], "m:pdf")
        self.assertIn("documents", repo["topics"])


if __name__ == "__main__":
    unittest.main()
