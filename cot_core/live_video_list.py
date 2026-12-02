"""GUI-independent video search and sorting for a complete YouTube channel list."""
from __future__ import annotations


def filter_and_sort_videos(videos: list[dict], query: str = "", sort_by: str = "Newest first") -> list[dict]:
    query = (query or "").strip().casefold()
    items = [v for v in videos if query in
             (str(v.get("title") or "") + " " + str(v.get("youtube_id") or "") +
              " " + str(v.get("privacy") or "")).casefold()]
    if sort_by == "Title A–Z":
        return sorted(items, key=lambda v: ((v.get("title") or "").casefold(), v.get("youtube_id") or ""))
    if sort_by == "Title Z–A":
        return sorted(items, key=lambda v: ((v.get("title") or "").casefold(), v.get("youtube_id") or ""), reverse=True)
    if sort_by == "Oldest first":
        return sorted(items, key=lambda v: (v.get("published_at") or "", (v.get("title") or "").casefold()))
    if sort_by == "Visibility":
        return sorted(items, key=lambda v: (v.get("privacy") or "", (v.get("title") or "").casefold()))
    return sorted(items, key=lambda v: (v.get("published_at") or "", (v.get("title") or "").casefold()), reverse=True)
