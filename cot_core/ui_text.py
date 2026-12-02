"""Small pure UI layout helpers, independently testable without Tk or Windows."""
from __future__ import annotations

def end_ellipsize(title: str, limit: int) -> str:
    """Always retain the start of a title, never the end instead."""
    text = " ".join(str(title or "Untitled").split())
    if len(text) <= limit:
        return text
    return text[:max(1, limit - 1)].rstrip() + "…"
