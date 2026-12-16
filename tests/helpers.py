"""Shared helpers for the test suite."""

from __future__ import annotations

import importlib.util
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
FIXTURES = ROOT / "tests" / "fixtures"

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def load_script(name: str):
    """Import scripts/<name>.py as a module."""
    spec = importlib.util.spec_from_file_location(f"ct_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# File modes such as 0o700 do not exist on Windows (NTFS uses ACLs), so the tests that check them run on POSIX only.
# The code that sets the modes is still exercised on Windows by the other tests; it just cannot be asserted there.
POSIX_ONLY = unittest.skipIf(os.name != "posix", "POSIX permission bits do not exist on Windows")
