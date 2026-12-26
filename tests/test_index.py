import gzip
import json
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from tests.helpers import ROOT, load_script

ix = load_script("index")
bi = load_script("build_index")
rep = load_script("reputation")

NOW = datetime(2026, 12, 16, tzinfo=timezone.utc)


def entry(ident, description, topics=(), stars=150, pushed="2026-11", **extra):
    data = {
        "id": ident,
        "kind": "skill",
        "description": description,
        "topics": list(topics),
        "stars": stars,
        "pushed": pushed,
        "created": "2026-01",
        "license": "MIT",
        "owner_type": "User",
        "sources": ["topic:claude-skills"],
    }
    data.update(extra)
    return data


class IndexFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ct-index-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.path = self.tmp / "index.jsonl.gz"
        data = {
            "schema_version": 1,
            "generated_at": "2026-12-16",
            "sources": {"github_search": ["topic:claude-skills stars:>=20"]},
            "entries": [
                entry("a/pdf-tables-skill", "Extract tables from PDF files into Excel", ["pdf", "claude-skills"]),
                entry("b/seo-writer", "Write SEO blog posts", ["seo", "marketing"]),
                entry("c/price-alert", "Track product prices and send an email alert when they drop", ["scraping"]),
                entry("d/market:pdf-merge", "Merge and split PDF documents", ["pdf"], kind="plugin", marketplace="d-tools"),
            ],
        }
        bi.write(data, self.path)

    def test_written_index_loads_back_with_its_header(self):
        loaded = ix.load(self.path)
        self.assertEqual(loaded["generated_at"], "2026-12-16")
        self.assertEqual(loaded["count"], 4)
        self.assertEqual([e["id"] for e in loaded["entries"]][0], "a/pdf-tables-skill")

    def test_one_entry_per_line_sorted_so_refreshes_diff_small(self):
        lines = gzip.decompress(self.path.read_bytes()).decode("utf-8").splitlines()
        self.assertEqual(len(lines), 5)
        ids = [json.loads(line)["id"] for line in lines[1:]]
        self.assertEqual(ids, sorted(ids, key=str.lower))

    def test_candidates_rank_the_entries_that_share_the_rare_words_first(self):
        found = [e["id"] for e, _ in ix.candidates(["pdf table extraction"], path=self.path)]
        self.assertEqual(found[0], "a/pdf-tables-skill")
        self.assertIn("d/market:pdf-merge", found)
        self.assertNotIn("b/seo-writer", found)

    def test_a_stem_matches_other_forms_of_the_word(self):
        found = [e["id"] for e, _ in ix.candidates(["price tracking"], path=self.path)]
        self.assertEqual(found, ["c/price-alert"])

    def test_missing_or_broken_file_is_an_empty_index(self):
        self.assertEqual(ix.load(self.tmp / "missing.jsonl")["entries"], [])
        broken = self.tmp / "broken.jsonl"
        broken.write_text("{not json\n", encoding="utf-8")
        self.assertEqual(ix.load(broken)["entries"], [])
        self.assertEqual(ix.candidates(["pdf"], path=broken), [])

    def test_entries_become_search_items_the_trust_policy_can_judge(self):
        plugin = ix.load(self.path)["entries"][-1]
        item = ix.as_repo(plugin)
        self.assertEqual(
            (item["full_name"], item["name"], item["html_url"]),
            ("d/market:pdf-merge", "pdf-merge", "https://github.com/d/market"),
        )
        trust, _ = rep.trust_level(item["stargazers_count"], item["pushed_at"], False, "MIT", now=NOW)
        self.assertEqual(trust, "established")
        old = ix.as_repo(entry("e/old", "x", stars=500, pushed="2024-01"))
        self.assertEqual(rep.trust_level(old["stargazers_count"], old["pushed_at"], False, "MIT", now=NOW)[0], "stale")


class BuildTests(unittest.TestCase):
    def test_stars_are_rounded_down_and_exact_at_the_trust_thresholds(self):
        self.assertEqual([bi.round_stars(n) for n in (19, 20, 99, 100, 109, 1234, 56789)], [19, 20, 99, 100, 100, 1200, 56000])

    def test_kind_comes_from_the_words_a_repository_uses(self):
        self.assertEqual(bi.kind_of("pdf-skill", "Extract PDF tables", []), "skill")
        self.assertEqual(bi.kind_of("tools", "A Claude Code plugin marketplace", []), "plugin")
        self.assertEqual(bi.kind_of("gh-server", "GitHub server", ["mcp-server"]), "mcp")
        self.assertEqual(bi.kind_of("lib", "A parser", ["python"]), "repo")

    def test_only_active_repositories_with_enough_stars_are_kept(self):
        base = {"full_name": "o/r", "stargazers_count": 50, "pushed_at": "2026-11-01T00:00:00Z"}
        self.assertTrue(bi.keep(base, 20, NOW))
        self.assertFalse(bi.keep({**base, "stargazers_count": 19}, 20, NOW))
        self.assertFalse(bi.keep({**base, "archived": True}, 20, NOW))
        self.assertFalse(bi.keep({**base, "pushed_at": "2024-01-01T00:00:00Z"}, 20, NOW))

    def test_a_query_over_the_1000_cap_is_split_by_stars_until_each_part_fits(self):
        repos = [{"full_name": f"o/r{i}", "stargazers_count": i} for i in range(20, 2620)]  # 2600 results

        class FakeApi:
            calls = 0

            def search(self, query, page):
                FakeApi.calls += 1
                stars = query.split("stars:")[1].split()[0]
                if stars.startswith(">="):
                    low, high = int(stars[2:]), 10**9
                else:
                    low, high = (int(x) for x in stars.split(".."))
                hits = sorted((r for r in repos if low <= r["stargazers_count"] <= high), key=lambda r: -r["stargazers_count"])
                return {"total_count": len(hits), "items": hits[(page - 1) * 100 : page * 100]}

        found = bi.search_all(FakeApi(), "topic:x", 20, NOW, lambda message: None)
        self.assertEqual(sorted(r["full_name"] for r in found), sorted(r["full_name"] for r in repos))
        self.assertLess(FakeApi.calls, 60)

    def test_marketplace_plugins_inherit_the_repository_numbers(self):
        import base64

        market = {
            "name": "tools",
            "plugins": [
                {"name": "pdf merge", "description": "Merge PDF files", "keywords": ["pdf"]},
                {"name": "no-description"},
                {"name": "seo", "description": "SEO posts", "category": "marketing"},
            ],
        }

        class FakeApi:
            def get(self, path):
                return {"content": base64.b64encode(json.dumps(market).encode()).decode()}

        host = {"id": "o/tools", "stars": 300, "pushed": "2026-11", "created": "2025-01", "license": "MIT", "owner_type": "User"}
        found = bi.marketplace_entries(FakeApi(), host)
        self.assertEqual([e["id"] for e in found], ["o/tools:pdf-merge", "o/tools:seo"])
        self.assertEqual((found[0]["stars"], found[0]["marketplace"], found[1]["topics"]), (300, "tools", ["marketing"]))

    def test_lists_without_an_open_license_are_skipped(self):
        class FakeApi:
            def get(self, path):
                if path.endswith("README.md"):
                    import base64

                    return {"content": base64.b64encode(b"see https://github.com/a/b and https://github.com/topics/x").decode()}
                return {"license": {"spdx_id": self.spdx}}

        api = FakeApi()
        api.spdx = "MIT"
        self.assertEqual(bi.list_links(api, "l/awesome", "README.md"), ["a/b"])
        api.spdx = None
        self.assertEqual(bi.list_links(api, "l/awesome", "README.md"), [])


class BudgetTests(unittest.TestCase):
    def test_over_budget_the_broad_entries_with_fewest_stars_go_first(self):
        tmp = Path(tempfile.mkdtemp(prefix="ct-budget-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        topic = [entry(f"t/skill{i}", f"skill number {i} " * 5, stars=20) for i in range(30)]
        broad = [
            entry(f"b/repo{i}", f"repository {i} with words {i * 7919} " * 5, stars=100 + i, sources=["topic:claude-code"])
            for i in range(300)
        ]
        data = {"schema_version": 1, "generated_at": "2026-12-16", "entries": topic + broad}
        full = len(bi.pack({}, topic + broad))
        written = bi.write(data, tmp / "i.jsonl.gz", budget=full - 2000)
        kept = {e["id"] for e in ix.load(tmp / "i.jsonl.gz")["entries"]}
        self.assertLess(written, 330)
        self.assertLessEqual((tmp / "i.jsonl.gz").stat().st_size, full - 2000)
        self.assertTrue({e["id"] for e in topic} <= kept)
        self.assertIn("b/repo299", kept)
        self.assertNotIn("b/repo0", kept)

    def test_the_stemmer_joins_the_forms_a_search_needs(self):
        pairs = [
            ("tables", "table"),
            ("extraction", "extract"),
            ("scraping", "scraper"),
            ("automation", "automate"),
            ("prices", "price"),
        ]
        for a, b in pairs:
            self.assertEqual(ix.stem(a), ix.stem(b), (a, b))
        self.assertNotEqual(ix.stem("test"), ix.stem("text"))


class ShippedIndexTests(unittest.TestCase):
    def test_shipped_index_is_small_and_has_only_metadata(self):
        path = ROOT / "data" / "index.jsonl.gz"
        self.assertLess(path.stat().st_size, 2_000_000)
        data = ix.load(path)
        self.assertGreater(len(data["entries"]), 1000)
        allowed = set(bi.SHIPPED_FIELDS)
        for item in data["entries"]:
            self.assertLessEqual(set(item), allowed, item["id"])
            self.assertLessEqual(len(item.get("description") or ""), bi.SHIPPED_DESCRIPTION)


if __name__ == "__main__":
    unittest.main()


class MarketplaceSourceTests(unittest.TestCase):
    """Bug: every plugin of a marketplace showed the marketplace's stars and trust, even when its code was in
    someone else's repository."""

    def test_where_the_code_of_a_listed_plugin_lives(self):
        host = "someone/market"
        for source in ("./plugins/x", "plugins/x", ".", None, "", {"source": "github", "repo": "Someone/Market"},
                       "https://github.com/someone/market.git", {"source": "url", "url": "https://github.com/someone/market"}):  # fmt: skip
            self.assertFalse(bi.lives_elsewhere(source, host), source)
        for source in ({"source": "github", "repo": "other/tool"}, "https://github.com/other/tool",
                       {"source": "url", "url": "https://gitlab.com/other/tool.git"}, "git@github.com:other/tool.git"):  # fmt: skip
            self.assertTrue(bi.lives_elsewhere(source, host), source)

    def test_entries_say_when_the_plugin_is_external_and_the_flag_is_shipped(self):
        import base64
        import json

        market = {
            "name": "market",
            "plugins": [
                {"name": "inside", "description": "Lives in the marketplace repository", "source": "./plugins/inside"},
                {"name": "outside", "description": "Lives in another repository", "source": {"source": "github", "repo": "o/t"}},
            ],
        }

        class FakeApi:
            def get(self, path):
                return {"content": base64.b64encode(json.dumps(market).encode()).decode()}

        host = {
            "id": "someone/market",
            "stars": 3800,
            "pushed": "2026-05",
            "created": "2025-01",
            "license": "MIT",
            "owner_type": "User",
        }
        inside, outside = bi.marketplace_entries(FakeApi(), host)
        self.assertEqual((inside["external"], outside["external"]), (False, True))
        self.assertNotIn("external", bi.compact(inside))
        self.assertTrue(bi.compact(outside)["external"])
        self.assertTrue(ix.as_repo(bi.compact(outside))["external"])


class BuildCatalogTests(unittest.TestCase):
    """build_catalog.py had no test at all; these run it against invented answers, with no network."""

    def setUp(self):
        self.bc = load_script("build_catalog")

    def test_front_matter_reads_plain_and_folded_values(self):
        text = "---\nname: pdf\ndescription: >\n  Extract tables\n  from PDF files\nlicense: MIT\n---\n# Body\nname: not this\n"
        self.assertEqual(self.bc.front_matter(text), {"name": "pdf", "description": "Extract tables from PDF files"})
        self.assertEqual(self.bc.front_matter('---\ndescription: "Quoted"\n---\n'), {"description": "Quoted"})
        self.assertEqual(self.bc.front_matter("no front matter\nname: x\n"), {})
        self.assertEqual(self.bc.front_matter(""), {})

    def test_source_url_of_each_kind_of_plugin_source(self):
        repo = "anthropics/claude-plugins-official"
        self.assertEqual(self.bc.source_url({"source": "./plugins/a"}, repo), f"https://github.com/{repo}/tree/main/plugins/a")
        self.assertEqual(self.bc.source_url({"source": {"repo": "o/t"}}, repo), "https://github.com/o/t")
        self.assertEqual(self.bc.source_url({"source": {"url": "https://example.org/x.git"}}, repo), "https://example.org/x")
        self.assertEqual(self.bc.source_url({"homepage": "https://example.org"}, repo), "https://example.org")
        self.assertEqual(self.bc.source_url({}, repo), f"https://github.com/{repo}")

    def test_build_makes_one_entry_per_plugin_and_per_skill(self):
        import json
        from unittest import mock

        files = {
            ("anthropics/claude-plugins-official", ".claude-plugin/marketplace.json"): json.dumps(
                {
                    "name": "claude-plugins-official",
                    "plugins": [
                        {
                            "name": "zeta",
                            "description": "Does  zeta\nthings",
                            "source": {"repo": "o/zeta"},
                            "category": "data",
                            "author": {"name": "Zeta Inc"},
                            "tags": ["etl"],
                        },  # fmt: skip
                        {"name": "alpha", "source": "./plugins/alpha"},
                    ],
                }
            ),
            ("anthropics/skills", ".claude-plugin/marketplace.json"): json.dumps(
                {"name": "anthropic-agent-skills", "plugins": [{"name": "docs", "skills": ["./skills/pdf"]}]}
            ),
            ("anthropics/skills", "skills/pdf/SKILL.md"): "---\nname: pdf\ndescription: Work with PDF files\n---\n",
        }
        with mock.patch.object(self.bc, "file_text", lambda repo, path: files[(repo, path)]):
            data = self.bc.build()
        self.assertEqual(
            [e["id"] for e in data["entries"]],
            ["anthropic-agent-skills:pdf", "claude-plugins-official:alpha", "claude-plugins-official:zeta"],
        )
        zeta = data["entries"][2]
        self.assertEqual(
            (zeta["description"], zeta["keywords"], zeta["publisher"], zeta["url"], zeta["install"]),
            (
                "Does zeta things",
                ["etl", "data"],
                "Zeta Inc",
                "https://github.com/o/zeta",
                "/plugin install zeta@claude-plugins-official",
            ),
        )
        self.assertEqual(data["entries"][1]["publisher"], "Anthropic")
        self.assertEqual(data["entries"][0]["install"], "/plugin install docs@anthropic-agent-skills")
        self.assertEqual((data["schema_version"], len(data["sources"])), (1, 2))
