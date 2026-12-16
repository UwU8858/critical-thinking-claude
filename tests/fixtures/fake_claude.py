#!/usr/bin/env python3
"""Stand-in for `claude -p` used by the tests: no network, no model.

It solves the task only when the arm installed the invented helper skill or plugin, and it records the
arguments it received when FAKE_CLAUDE_LOG is set.
"""

import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
prompt = sys.stdin.read()
log = os.environ.get("FAKE_CLAUDE_LOG")
if log:
    with open(log, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"args": args, "prompt": prompt, "journal_dir": os.environ.get("CT_JOURNAL_DIR")}) + "\n")

plugin_dirs = [args[i + 1] for i, a in enumerate(args) if a == "--plugin-dir"]
solves = Path(".claude/skills/helper-skill/SKILL.md").exists() or any(Path(p).name == "helper-plugin" for p in plugin_dirs)
if solves:
    Path("textutils.py").write_text(
        '"""Tiny text helpers (invented test project)."""\nimport re\n\n\n'
        'def slugify(text):\n    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")\n',
        encoding="utf-8",
    )


def write_files(variable):
    """FAKE_CLAUDE_FILES / FAKE_CLAUDE_FILES_IF_SOLVES: JSON {path: text | [text, repeat]}; FAKE_CLAUDE_SYMLINK:
    JSON {name: target} creates symbolic links (to test that they are never followed)."""
    for name, content in json.loads(os.environ.get(variable, "{}")).items():
        target = Path(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content[0] * content[1] if isinstance(content, list) else content, encoding="utf-8")


write_files("FAKE_CLAUDE_FILES")
if solves:
    write_files("FAKE_CLAUDE_FILES_IF_SOLVES")
for link, target in json.loads(os.environ.get("FAKE_CLAUDE_SYMLINK", "{}")).items():
    os.symlink(target, link)

print(
    json.dumps(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": "done",
            "total_cost_usd": 0.06 if solves else 0.10,
            "duration_api_ms": 1200,
            "num_turns": 3,
            "usage": {"input_tokens": 100, "cache_read_input_tokens": 50, "output_tokens": 40},
        }
    )
)
