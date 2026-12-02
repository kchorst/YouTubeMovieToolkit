"""Reserved still-image roles shared by the legacy and mixed movie builders.

A source can have at most one non-excluded final.* image. Never make a
nondeterministic choice among duplicate 'final' files: abort and ask the user.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

from cot_core.image_support import IMAGE_EXTENSIONS


def reserved_role(path: str) -> str:
    name, ext = os.path.splitext(os.path.basename(path))
    if ext.lower() not in IMAGE_EXTENSIONS:
        return ""
    if name.casefold() == "final":
        return "final"
    if name.casefold() == "thumbnail":
        return "thumbnail"
    return ""


def _normalized_relative(path: str) -> str:
    return path.replace("\\", "/").casefold().strip("/")


def find_reserved(root: str, role: str, *, exclusions: Iterable[str] = ()) -> list[str]:
    """Scan only source folders; never descend into hidden workspace/Exclude."""
    if role not in {"final", "thumbnail"}:
        raise ValueError(f"Invalid reserved-image role: {role}")
    excluded = {_normalized_relative(p) for p in exclusions}
    matches = []
    for current, dirs, filenames in os.walk(root):
        dirs[:] = sorted((d for d in dirs if not d.startswith('.') and d.casefold() != 'exclude'), key=str.casefold)
        for filename in sorted(filenames, key=str.casefold):
            if reserved_role(filename) != role:
                continue
            full = os.path.join(current, filename)
            if _normalized_relative(os.path.relpath(full, root)) not in excluded:
                matches.append(full)
    return matches


def final_image(root: str, *, exclusions: Iterable[str] = ()) -> str:
    paths = find_reserved(root, 'final', exclusions=exclusions)
    if len(paths) > 1:
        rels = ', '.join(os.path.relpath(p, root) for p in paths[:5])
        raise ValueError(f"Multiple designated final.* images found: {rels}. Keep or include only one final.* image.")
    return paths[0] if paths else ''


def thumbnail_image(root: str, *, exclusions: Iterable[str] = ()) -> str:
    """Prefer thumbnail.jpg; other supported image types may be used as a source.

    Thumbnails are NOT automatically placed on the movie timeline.
    """
    paths = find_reserved(root, 'thumbnail', exclusions=exclusions)
    if not paths:
        return ''
    def ranking(p: str) -> tuple[int, str]:
        ext = Path(p).suffix.lower()
        return ({'.jpg': 0, '.jpeg': 1, '.png': 2}.get(ext, 3), p.casefold())
    return sorted(paths, key=ranking)[0]
