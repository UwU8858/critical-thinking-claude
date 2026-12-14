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
        self.assertIn("without `--yes`", text)  # the command must ask before spending anything
        for name in re.findall(r"scripts/([a-z_]+\.py)", text):
            self.assertTrue((ROOT / "scripts" / name).exists(), msg=name)

    def test_skill_describes_the_comparison_step_and_its_guard(self):
        text = (ROOT / "skills" / "critical-thinking" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("## 5. Compare against doing nothing (optional)", text)
        self.assertIn("compare.py", text)
        self.assertIn("never pass `--yes` on your own", text)
        steps = re.findall(r"^## (\d+)\.", text, re.M)
        self.assertEqual(steps, [str(n) for n in range(0, 8)])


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
            "UserPromptSubmit": {"prompt": "add a search box to the shop page", "cwd": "/x/demo-shop",
                                 "session_id": "abc", "hook_event_name": "UserPromptSubmit"},
            "PostToolUse": {"tool_name": "Skill", "tool_input": {"skill": "pdf"}, "cwd": "/x/demo-shop",
                            "session_id": "abc", "hook_event_name": "PostToolUse"},
        }
        with tempfile.TemporaryDirectory() as data_dir:
            env = dict(os.environ, CLAUDE_PLUGIN_ROOT=str(ROOT), CT_JOURNAL_DIR=data_dir)
            env.pop("CT_JOURNAL", None)
            for event, payload in payloads.items():
                command = hooks[event][0]["hooks"][0]["command"]
                result = subprocess.run(command, shell=True, input=json.dumps(payload), env=env,
                                        capture_output=True, text=True, timeout=30)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""), msg=event)
            lines = (Path(data_dir) / "journal.jsonl").read_text(encoding="utf-8").splitlines()
            types = [json.loads(line)["type"] for line in lines]
            self.assertEqual(types, ["prompt", "skill"])

    @unittest.skipIf(os.name != "posix", "hook commands are POSIX shell commands")
    def test_hook_command_survives_garbage_and_missing_script(self):
        command = self.hooks()["UserPromptSubmit"][0]["hooks"][0]["command"]
        for root in (str(ROOT), "/nonexistent-plugin-root"):
            env = dict(os.environ, CLAUDE_PLUGIN_ROOT=root)
            result = subprocess.run(command, shell=True, input="}{", env=env, capture_output=True, text=True,
                                    timeout=30)
            self.assertEqual((result.returncode, result.stdout), (0, ""), msg=root)


if __name__ == "__main__":
    unittest.main()
