"""Non-destructive, explicit association between one saved metadata row and one MP4.

The operation changes CSV data only; it never renames, copies, moves or changes
source media. Replacing links is always a user-confirmed action.
"""
from __future__ import annotations
import os
from pathlib import Path

MOVIE_COLUMNS = ("video_file_music", "video_file_silent", "video_file")


class MovieLinkConflict(ValueError):
    """The saved draft currently references one or more different movie files."""
    def __init__(self, existing: list[str], requested: str):
        self.existing = existing
        self.requested = requested
        super().__init__("This draft already references a different MP4. Confirm replacement explicitly.")


def _normalized(path: str) -> str:
    return os.path.normcase(os.path.abspath(path)) if path else ""


def link_movie_to_metadata_row(rows: list[dict], index: int, movie: str,
                               *, allow_replace: bool = False) -> bool:
    """Return True if changed; prevent duplicates and unintended reassignment.

    Caller must confirm any conflict, then call again with allow_replace=True.
    Existing metadata fields unrelated to movie links are preserved.
    """
    if not movie:
        return False
    selected = os.path.abspath(movie)
    if Path(selected).suffix.lower() != ".mp4" or not os.path.isfile(selected):
        raise ValueError("Select an existing .mp4 file before linking it to the draft.")
    for other_index, row in enumerate(rows):
        if other_index == index:
            continue
        if any(_normalized(str(row.get(key, "") or "")) == _normalized(selected)
               for key in MOVIE_COLUMNS):
            raise ValueError("This MP4 is already linked to another saved draft. No changes were made.")
    row = rows[index]
    existing = [str(row.get(key, "") or "").strip() for key in MOVIE_COLUMNS]
    existing = [v for v in existing if v]
    conflicting = [v for v in existing if _normalized(v) != _normalized(selected)]
    if conflicting and not allow_replace:
        raise MovieLinkConflict(existing, selected)
    if conflicting:
        for key in MOVIE_COLUMNS:
            row[key] = ""
        row["video_file_silent"] = selected
        return True
    if not existing:
        row["video_file_silent"] = selected
        return True
    return False
