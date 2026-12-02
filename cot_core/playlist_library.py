"""Channel video browser: complete uploads, grounded visibility, searchable selections.

The YouTube uploads playlist supplies stable order; videos.list supplies authoritative
current title, visibility and published date. Unavailable video properties remain
'unknown' rather than being inferred from a playlist or a title.
"""
from __future__ import annotations

from typing import Callable

from cot_core.youtube_requests import RequestBudget


def channel_videos(youtube, *, stop_event=None, progress: Callable[[int], None] | None = None,
                   budget=None) -> list[dict]:
    """Enumerate ALL channel uploads and enrich in 50-id batches; never truncate silently."""
    budget = budget or RequestBudget.start(300, stop_event)
    ch = budget.read(youtube.channels().list(part="contentDetails", mine=True), attempts=3)
    items = ch.get("items") or []
    if not items:
        return []
    uploads_id = (((items[0].get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads"))
    if not uploads_id:
        return []
    token = None
    seen: set[str] = set()
    seen_tokens: set[str] = set()
    raw: list[dict] = []
    while True:
        result = budget.read(youtube.playlistItems().list(
            part="snippet,contentDetails", playlistId=uploads_id,
            maxResults=50, pageToken=token,
        ), attempts=3)
        for row in result.get("items") or []:
            sn = row.get("snippet") or {}
            vid = (row.get("contentDetails") or {}).get("videoId") or (sn.get("resourceId") or {}).get("videoId")
            if vid and vid not in seen:
                seen.add(vid)
                raw.append({"video_id":vid, "title":sn.get("title") or vid,
                            "published_at":sn.get("publishedAt") or "",
                            "visibility":"unknown", "description":"", "tags":[]})
        if progress:
            progress(len(raw))
        token = result.get("nextPageToken")
        if not token:
            break
        if token in seen_tokens:
            raise RuntimeError("YouTube repeated a video page token. Refresh to try again.")
        seen_tokens.add(token)
    for offset in range(0, len(raw), 50):
        chunk = raw[offset:offset + 50]
        # May be restricted for some videos; retain its row and mark unknown.
        result = budget.read(youtube.videos().list(
            part="snippet,status", id=",".join(v["video_id"] for v in chunk), maxResults=50), attempts=3)
        looked_up = {it.get("id"): it for it in result.get("items") or []}
        for video in chunk:
            item = looked_up.get(video["video_id"])
            if not item:
                continue
            sn, st = item.get("snippet") or {}, item.get("status") or {}
            video["title"] = sn.get("title") or video["title"]
            video["published_at"] = sn.get("publishedAt") or video["published_at"]
            video["visibility"] = st.get("privacyStatus") or "unknown"
            video["description"] = sn.get("description") or ""
            video["tags"] = list(sn.get("tags") or [])
    return raw


def filtered_videos(videos: list[dict], text: str = "", visibility: str = "All",
                    sort: str = "Newest first") -> list[dict]:
    needle = (text or "").strip().casefold()
    result = [v for v in videos if
              (not needle or needle in " ".join((
                  v.get("title", ""), v.get("video_id", ""),
                  v.get("description", ""), " ".join(v.get("tags") or [])
              )).casefold())
              and (visibility == "All" or v.get("visibility", "unknown").casefold() == visibility.casefold())]
    if sort == "Title A–Z":
        result.sort(key=lambda x: (x.get("title", "").casefold(), x.get("video_id", "")))
    elif sort == "Title Z–A":
        result.sort(key=lambda x: (x.get("title", "").casefold(), x.get("video_id", "")), reverse=True)
    elif sort == "Oldest first":
        result.sort(key=lambda x: (x.get("published_at", ""), x.get("video_id", "")))
    else:
        result.sort(key=lambda x: (x.get("published_at", ""), x.get("video_id", "")), reverse=True)
    return result


def action_feedback(operation: str, successful: int, skipped: int, failures: int, cancelled: bool = False) -> tuple[str, str]:
    """Consistent, unambiguous status (kind, message), including partial outcomes."""
    state = "Stopped" if cancelled else ("Partial" if failures else "Complete")
    kind = "warning" if cancelled or failures else "success"
    return kind, (f"{operation}: {state} — {successful} successful, {skipped} already present/skipped, "
                  f"{failures} failed" + (". Review details below." if failures else "."))


def video_playlist_memberships(youtube, playlists: list[dict], *, stop_event=None,
                               progress: Callable[[int, int], None] | None = None, budget=None
                               ) -> tuple[dict[str, set[str]], dict[str, str]]:
    """Read actual memberships of each user playlist; errors are never treated as none.

    Returns (video_id -> set of playlist IDs, playlist_id -> error). Only
    editable user playlists supplied by the caller are queried. Reads do not
    alter any YouTube video or membership, and stop is cooperative.
    """
    from cot_core.playlist_membership import playlist_videos
    index: dict[str, set[str]] = {}
    errors: dict[str, str] = {}
    budget = budget or RequestBudget.start(300, stop_event)
    for number, playlist in enumerate(playlists, 1):
        if stop_event is not None and stop_event.is_set():
            errors[playlist["id"]] = "Refresh stopped"
            break
        pid = playlist["id"]
        try:
            for video in playlist_videos(youtube, pid, budget=budget):
                index.setdefault(video.video_id, set()).add(pid)
        except TimeoutError as exc:
            errors.update({record["id"]: str(exc) for record in playlists[number - 1:]})
            break
        except Exception as exc:
            errors[pid] = str(exc)
        if stop_event is not None and stop_event.is_set():
            errors[pid] = "Refresh stopped; partial membership data"
            break
        if progress:
            progress(number, len(playlists))
    return index, errors
