"""Path safety helpers: every path that goes into or comes out of a results folder passes through here.

``resolve_inside(root, rel)`` accepts only a relative, forward-slash path with no ``..`` whose every existing
component is a real folder or file (never a symbolic link) and that stays inside ``root`` once resolved.

Python 3.10+, standard library only.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath, PureWindowsPath


class UnsafePath(ValueError):
    """The path would leave its folder, or goes through a symbolic link."""


def check_relative(rel: object) -> PurePosixPath:
    if not isinstance(rel, str) or not rel.strip() or "\x00" in rel or "\\" in rel:
        raise UnsafePath("empty or malformed path")
    pure = PurePosixPath(rel)
    if pure.is_absolute() or PureWindowsPath(rel).drive or ".." in pure.parts:
        raise UnsafePath("absolute paths and '..' are not allowed")
    if not pure.parts:
        raise UnsafePath("empty path")
    return pure


def resolve_inside(root: Path, rel: object) -> Path:
    """The absolute location of ``rel`` under ``root``, or :class:`UnsafePath`. The file need not exist."""
    pure = check_relative(rel)
    base = Path(root).resolve()
    current = base
    for part in pure.parts:
        current = current / part
        if current.is_symlink():
            raise UnsafePath("symbolic links are not followed")
    full = current.resolve()
    try:
        full.relative_to(base)
    except ValueError as exc:
        raise UnsafePath("path leaves its folder") from exc
    return full


def is_safe(root: Path, rel: object) -> bool:
    try:
        resolve_inside(root, rel)
        return True
    except (UnsafePath, OSError):
        return False


def write_inside(root: Path, rel: str, data: bytes) -> Path:
    target = resolve_inside(root, rel)
    target.parent.mkdir(parents=True, exist_ok=True)
    resolve_inside(root, rel)  # again: the folders now exist, so a planted link in between is caught
    target.write_bytes(data)
    return target


def slug(name: str, used: set[str] | None = None, fallback: str = "item") -> str:
    """A folder-name-safe version of ``name``; unique among ``used`` (which it updates)."""
    base = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.") or fallback
    base = base[:60]
    result, number = base, 2
    while used is not None and result in used:
        result = f"{base}-{number}"
        number += 1
    if used is not None:
        used.add(result)
    return result
