"""Safe upload-next eligibility for *saved* local metadata drafts.

An MP4 chosen in the UI is not sufficient: the persisted CSV row must actually
reference that same MP4, so the uploader cannot silently upload the wrong video.
"""
from __future__ import annotations

import os

VIDEO_FIELDS = ("video_file_music", "video_file_silent", "video_file")


def saved_draft_movie(row: dict | None, selected_movie: str = "") -> str:
    """Return a linked existing MP4 only when the saved row has a real title."""
    if not row or row.get("review_state") == "pending" or not str(row.get("title", "")).strip():
        return ""
    selected = os.path.normcase(os.path.abspath(selected_movie)) if selected_movie else ""
    if selected_movie and not os.path.isfile(selected_movie):
        return ""
    for field in VIDEO_FIELDS:
        candidate = str(row.get(field, "") or "").strip()
        if not candidate or not os.path.isfile(candidate) or not candidate.lower().endswith(".mp4"):
            continue
        if not selected or os.path.normcase(os.path.abspath(candidate)) == selected:
            return os.path.abspath(candidate)
    return ""
