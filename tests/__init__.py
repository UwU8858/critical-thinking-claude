"""Tests never talk to GitHub through the user's gh session."""
import os

os.environ.setdefault("CT_NO_GH", "1")
