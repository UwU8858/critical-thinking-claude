"""Standard output as UTF-8, whatever the console's own code page says.

The scripts print JSON that quotes text written by anybody: a line of a scanned file, a repository description.
Where Python picks a legacy code page for redirected output (Windows: cp1252), one character outside it, such as
a minus sign or any Chinese text, made the script end in a traceback instead of a result. JSON is UTF-8 anyway.

Python 3.10+, standard library only.
"""

from __future__ import annotations

import sys


def utf8_stdout() -> None:
    """Make ``sys.stdout`` and ``sys.stderr`` write UTF-8. Called once, by a script that runs as a command."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)  # a replaced stream (a test's StringIO) has none
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="backslashreplace")
        except (OSError, ValueError):
            pass  # a closed or odd stream: leave it as it is
