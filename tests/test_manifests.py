import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.helpers import ROOT


def load(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


class ManifestTests(unittest.TestCase):
    def test_plugin_json(self):
        plugin = load(".claude-plugin/plugin.json")
        self.assertEqual(plugin["name"], "critical-thinking")
        self.assertRegex(plugin["name"], r"^[a-z0-9]+(-[a-z0-9]+)*$")
        self.assertRegex(plugin["version"], r"^\d+\.\d+\.\d+$")
        self.assertEqual(plugin["license"], "MIT")
        self.assertTrue(plugin["author"]["name"])

    def test_marketplace_points_at_this_plugin(self):
        market = load(".claude-plugin/marketplace.json")
        plugin = load(".claude-plugin/plugin.json")
        self.assertEqual(market["name"], "critical-thinking-claude")
        self.assertTrue(market["owner"]["name"])
        names = [p["name"] for p in market["plugins"]]
        self.assertEqual(names, [plugin["name"]])  # entry name must equal the manifest name
        self.assertEqual(market["plugins"][0]["source"], "./")

    def test_version_matches_changelog(self):
        version = load(".claude-plugin/plugin.json")["version"]
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn(f"## [{version}]", changelog)

    def test_skills_have_matching_frontmatter(self):
        skills = sorted((ROOT / "skills").glob("*/SKILL.md"))
        self.assertEqual({p.parent.name for p in skills}, {"critical-thinking", "ct-profile"})
        for path in skills:
            text = path.read_text(encoding="utf-8")
            match = re.match(r"---\nname: (.+)\ndescription: (.+)\n---\n", text)
            self.assertIsNotNone(match, msg=str(path))
            self.assertEqual(match.group(1), path.parent.name)
            self.assertGreater(len(match.group(2)), 40)

    def test_skill_script_references_exist(self):
        for path in (ROOT / "skills").glob("*/SKILL.md"):
            for name in re.findall(r"scripts/([a-z_]+\.py)", path.read_text(encoding="utf-8")):
                self.assertTrue((ROOT / "scripts" / name).exists(), msg=f"{path.name}: {name}")


class CommandTests(unittest.TestCase):
    def test_ct_command_has_frontmatter_arguments_and_real_scripts(self):
        text = (ROOT / "commands" / "ct.md").read_text(encoding="utf-8")
        match = re.match(r"---\ndescription: (.+)\nargument-hint: (.+)\n---\n", text)
        self.assertIsNotNone(match)
        self.assertIn("$ARGUMENTS", text)
        self.assertIn("Only if I say yes", text)  # the command must ask before spending anything
        for name in re.findall(r"scripts/([a-z_]+\.py)", text):
            self.assertTrue((ROOT / "scripts" / name).exists(), msg=name)

    def test_skill_is_short_and_its_guard_and_references_exist(self):
        folder = ROOT / "skills" / "critical-thinking"
        text = (folder / "SKILL.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(text.splitlines()), 100)
        self.assertIn("Never pass `--yes` yourself", text)
        steps = re.findall(r"^(\d+)\. \*\*", text, re.M)
        self.assertEqual(steps, [str(n) for n in range(1, 9)])
        linked = re.findall(r"references/([a-z-]+\.md)", text)
        self.assertTrue(linked)
        for name in linked:
            self.assertTrue((folder / "references" / name).is_file(), name)
        offer = (folder / "references" / "test-offer.md").read_text(encoding="utf-8")
        self.assertIn("compare.py", offer)
        self.assertIn("Never pass `--yes` on your own", offer)
        for path in (folder / "references").glob("*.md"):  # every script a reference names must exist
            for name in re.findall(r"scripts/([a-z_]+\.py)", path.read_text(encoding="utf-8")):
                self.assertTrue((ROOT / "scripts" / name).exists(), msg=f"{path.name}: {name}")


class HooksTests(unittest.TestCase):
    def hooks(self):
        return load("hooks/hooks.json")["hooks"]

    def test_structure(self):
        hooks = self.hooks()
        self.assertEqual(set(hooks), {"UserPromptSubmit", "PostToolUse"})
        self.assertEqual(hooks["PostToolUse"][0]["matcher"], "Skill")
        for groups in hooks.values():
            for group in groups:
                for hook in group["hooks"]:
                    self.assertEqual(hook["type"], "command")
                    self.assertIn('"${CLAUDE_PLUGIN_ROOT}', hook["command"])  # quoted, per the docs

    @unittest.skipIf(os.name != "posix", "hook commands are POSIX shell commands")
    def test_hook_commands_run_through_a_shell_and_write_entries(self):
        hooks = self.hooks()
        payloads = {
            "UserPromptSubmit": {
                "prompt": "add a search box to the shop page",
                "cwd": "/x/demo-shop",
                "session_id": "abc",
                "hook_event_name": "UserPromptSubmit",
            },
            "PostToolUse": {
                "tool_name": "Skill",
                "tool_input": {"skill": "pdf"},
                "cwd": "/x/demo-shop",
                "session_id": "abc",
                "hook_event_name": "PostToolUse",
            },
        }
        with tempfile.TemporaryDirectory() as data_dir:
            env = dict(os.environ, CLAUDE_PLUGIN_ROOT=str(ROOT), CT_JOURNAL_DIR=data_dir)
            env.pop("CT_JOURNAL", None)
            for event, payload in payloads.items():
                command = hooks[event][0]["hooks"][0]["command"]
                result = subprocess.run(
                    command, shell=True, input=json.dumps(payload), env=env, capture_output=True, text=True, timeout=30
                )
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""), msg=event)
            lines = (Path(data_dir) / "journal.jsonl").read_text(encoding="utf-8").splitlines()
            types = [json.loads(line)["type"] for line in lines]
            self.assertEqual(types, ["prompt", "skill"])

    @unittest.skipIf(os.name != "posix", "hook commands are POSIX shell commands")
    def test_hook_command_survives_garbage_and_missing_script(self):
        command = self.hooks()["UserPromptSubmit"][0]["hooks"][0]["command"]
        for root in (str(ROOT), "/nonexistent-plugin-root"):
            env = dict(os.environ, CLAUDE_PLUGIN_ROOT=root)
            result = subprocess.run(command, shell=True, input="}{", env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual((result.returncode, result.stdout), (0, ""), msg=root)


if __name__ == "__main__":
    unittest.main()


class EvalCaseTests(unittest.TestCase):
    """The activation evals for `claude plugin eval` are plain files; their format is checked here, never run."""

    def cases(self):
        return sorted(p for p in (ROOT / "evals").iterdir() if p.is_dir())

    def test_every_case_has_the_documented_files(self):
        cases = self.cases()
        self.assertGreaterEqual(len(cases), 8)
        tags = []
        for case in cases:
            self.assertRegex(case.name, r"^[a-z][a-z0-9-]*$")
            prompt = (case / "prompt.md").read_text(encoding="utf-8")
            front = re.match(r"---\n(.*?)\n---\n\n(.+)", prompt, re.S)
            self.assertIsNotNone(front, case.name)
            self.assertTrue(front.group(2).strip())
            tags.append("should-not-fire" if "should-not-fire" in front.group(1) else "should-fire")
            yaml = (case / "case.yaml").read_text(encoding="utf-8")
            self.assertIn('schema_version: "1.1"', yaml)
            self.assertIn(f"name: {case.name}", yaml)
            self.assertIn("expected_outcome: |", yaml)
            graders = sorted((case / "graders").glob("*.md"))
            self.assertGreaterEqual(len(graders), 1)
            for grader in graders:
                text = grader.read_text(encoding="utf-8")
                header = re.match(r"---\ntype: (tool_used|llm|regex|file_exists|tool_order|baseline)\n(.*?)---\n", text, re.S)
                self.assertIsNotNone(header, grader)
                if header.group(1) == "tool_used":
                    self.assertIn("tool: Skill", text)
                    pattern = re.search(r"input_match: '(.+)'", text).group(1)
                    self.assertTrue(re.search(pattern, '{"skill": "critical-thinking:critical-thinking"}'))
                    self.assertEqual("max: 0" in text, "should-not-fire" in prompt)
        self.assertGreaterEqual(tags.count("should-fire"), 5)
        self.assertGreaterEqual(tags.count("should-not-fire"), 3)

    def test_the_regression_request_is_an_activation_case(self):
        text = (ROOT / "evals" / "simulated-users" / "prompt.md").read_text(encoding="utf-8")
        self.assertIn("simular usuarios con agentes", text)
