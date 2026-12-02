"""Stable YouTube playlist choices; playlist titles are not unique."""
from __future__ import annotations


def playlist_choice_labels(playlists: list[dict]) -> dict[str, str]:
    """Create user-readable labels mapped to stable YouTube playlist IDs."""
    choices = {}
    for playlist in playlists:
        pid = (playlist.get("id") or "").strip()
        if not pid:
            continue
        title = (playlist.get("title") or "Untitled").strip()
        choices[f"{title}  [{pid}]"] = pid
    return choices
