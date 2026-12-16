"""Tests never talk to GitHub through the user's gh session, and a hung test on CI prints where it hung."""

import faulthandler
import os

os.environ.setdefault("CT_NO_GH", "1")
if os.environ.get("CI"):
    faulthandler.dump_traceback_later(420, exit=True)  # the whole suite takes under a minute
