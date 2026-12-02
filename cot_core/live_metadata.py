from __future__ import annotations

from typing import Any, Callable, Dict, List

import sys


from cot_core.youtube_requests import RequestBudget


def _import_youtube_upload():
    try:
        import youtube_upload as yt_upload
        return yt_upload
    except ImportError as e:
        raise ImportError(
            "youtube_upload.py not found or missing dependencies. "
            "Ensure google-api-python-client and google-auth-oauthlib are installed."
        ) from e


def authenticate(*, budget=None):
    yt_upload = _import_youtube_upload()
    budget = budget or RequestBudget.start(120)
    return yt_upload.authenticate(cancel_event=budget.cancel_event, deadline=budget.deadline)


def get_channel_id(youtube: Any, *, budget=None) -> str:
    try:
        import cot_config as _cfg
        _cfg.load(gui_mode=True)
    except Exception:
        _cfg = None

    preferred = _cfg.get("YT_CHANNEL_ID", "") if _cfg else ""

    budget = budget or RequestBudget.start(120)
    response = budget.read(youtube.channels().list(part="id,snippet", mine=True), attempts=3)
    items = response.get("items", [])
    if not items:
        raise RuntimeError("No channel found for this account.")

    channels = []
    for it in items:
        cid = it.get("id", "")
        title = (it.get("snippet") or {}).get("title", "")
        if cid:
            channels.append((cid, title))

    if preferred:
        if any(cid == preferred for cid, _title in channels):
            return preferred
        raise PermissionError("The connected account does not have access to the channel selected in Settings.")

    if len(channels) == 1:
        chosen = channels[0][0]
        if _cfg and not preferred:
            try:
                _cfg.set("YT_CHANNEL_ID", chosen, save_now=True)
            except Exception:
                pass
        return chosen

    # Multiple channels available: prompt if interactive.
    try:
        is_tty = bool(getattr(sys.stdin, "isatty", lambda: False)())
    except Exception:
        is_tty = False

    if not is_tty:
        raise RuntimeError("Multiple YouTube channels are connected. Select the intended YT_CHANNEL_ID in Settings before editing live videos; no channel was chosen automatically.")

    print("\n  Multiple YouTube channels detected for this Google account:")
    for i, (cid, title) in enumerate(channels, 1):
        label = title or "(no title)"
        print(f"    {i}. {label}  [{cid}]")

    while True:
        sel = input("\n  Select channel number (or Enter for 1): ").strip()
        if not sel:
            idx = 1
            break
        if sel.isdigit() and 1 <= int(sel) <= len(channels):
            idx = int(sel)
            break
        print("  Invalid selection.")

    chosen = channels[idx - 1][0]
    if _cfg:
        try:
            _cfg.set("YT_CHANNEL_ID", chosen, save_now=True)
        except Exception:
            pass
    return chosen


def fetch_all_channel_videos(youtube: Any, channel_id: str, *, budget=None) -> List[Dict[str, Any]]:
    budget = budget or RequestBudget.start(180)
    ch_resp = budget.read(youtube.channels().list(part="contentDetails", id=channel_id), attempts=3)
    try:
        uploads_playlist = (
            ch_resp["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
        )
    except (KeyError, IndexError) as e:
        raise RuntimeError(f"Error fetching uploads playlist: {e}") from e

    video_ids: List[str] = []
    seen_video_ids = set()
    page_token = None
    seen_pages = set()
    while True:
        params = {
            "part": "contentDetails",
            "playlistId": uploads_playlist,
            "maxResults": 50,
        }
        if page_token:
            params["pageToken"] = page_token

        resp = budget.read(youtube.playlistItems().list(**params), attempts=3)

        for item in resp.get("items", []):
            vid_id = item["contentDetails"]["videoId"]
            if vid_id in seen_video_ids:
                continue
            seen_video_ids.add(vid_id)
            video_ids.append(vid_id)

        page_token = resp.get("nextPageToken")
        if not page_token:
            break
        if page_token in seen_pages:
            raise RuntimeError("YouTube repeated a page. Refresh the channel before making changes.")
        seen_pages.add(page_token)

    if not video_ids:
        return []

    videos: List[Dict[str, Any]] = []
    seen_videos = set()
    for i in range(0, len(video_ids), 50):
        batch_ids = ",".join(video_ids[i : i + 50])
        resp = budget.read(youtube.videos().list(part="snippet,status", id=batch_ids), attempts=3)
        for item in resp.get("items", []):
            yt_id = item["id"]
            if yt_id in seen_videos:
                continue
            seen_videos.add(yt_id)
            videos.append(
                {
                    "youtube_id": yt_id,
                    "title": item["snippet"]["title"],
                    "published_at": item["snippet"]["publishedAt"][:10],
                    "privacy": item["status"]["privacyStatus"],
                }
            )

    for v in videos:
        privacy = v.get("privacy", "")
        title = v.get("title", "")
        is_draft = privacy == "private" and (
            (not title) or title.startswith("Video uploaded") or title == "Untitled"
        )
        v["is_draft"] = is_draft
        v["is_unlisted"] = privacy == "unlisted"
        v["studio_url"] = f"https://studio.youtube.com/video/{v['youtube_id']}/edit"

    privacy_order = {"private": 0, "unlisted": 1, "public": 2}
    videos.sort(key=lambda v: privacy_order.get(v.get("privacy", ""), 3))

    return videos


def get_live_video_metadata(youtube: Any, youtube_id: str, *, budget=None) -> Dict[str, Any] | None:
    yt_upload = _import_youtube_upload()
    return yt_upload.get_live_video_metadata(youtube, youtube_id, budget=budget)


def push_metadata_update(
    youtube: Any,
    youtube_id: str,
    title: str,
    description: str,
    tags_str: str,
    *,
    privacy: str | None = None,
    category: str | None = None,
    made_for_kids: bool | None = None,
    license: str | None = None,
    embeddable: bool | None = None,
    public_stats: bool | None = None,
    default_language: str | None = None,
    audio_language: str | None = None,
    paid_promo: bool | None = None,
    contains_synthetic_media: bool | None = None,
    raise_errors: bool = False,
    changed=None, expected=None, expected_channel_id=None, budget=None,
) -> bool:
    yt_upload = _import_youtube_upload()
    return yt_upload.push_metadata_update(
        youtube,
        youtube_id,
        title,
        description,
        tags_str,
        privacy=privacy,
        category=category,
        made_for_kids=made_for_kids,
        license=license,
        embeddable=embeddable,
        public_stats=public_stats,
        default_language=default_language,
        audio_language=audio_language,
        paid_promo=paid_promo,
        contains_synthetic_media=contains_synthetic_media,
        raise_errors=raise_errors, changed=changed, expected=expected,
        expected_channel_id=expected_channel_id, budget=budget,
    )




def delete_owned_video(youtube: Any, youtube_id: str, expected_channel_id: str, *, budget=None) -> bool:
    """Delete exactly one owned video, only after verifying YouTube channel identity.

    This must only be called after UI double-confirmation and typing the full ID.
    Playlist membership removal uses playlistItems.delete, never this endpoint.
    """
    import re
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", str(youtube_id or "")):
        raise ValueError("Invalid YouTube video ID; deletion blocked.")
    if not expected_channel_id or not expected_channel_id.startswith("UC"):
        raise ValueError("No confirmed YouTube channel ID; deletion blocked.")
    budget = budget or RequestBudget.start(120)
    response = budget.read(youtube.videos().list(part="snippet", id=youtube_id))
    items = response.get("items", [])
    if len(items) != 1 or items[0].get("id") != youtube_id:
        raise RuntimeError("Video not found for the connected account; deletion blocked.")
    actual_channel = (items[0].get("snippet") or {}).get("channelId", "")
    if actual_channel != expected_channel_id:
        raise PermissionError("Video channel does not match your selected YouTube channel; deletion blocked.")
    # A successful execute() means the API accepted the request; eventual listing
    # propagation is separate and cannot be claimed to have completed instantly.
    budget.mutate(youtube.videos().delete(id=youtube_id))
    return True

def bulk_privacy_change(
    youtube: Any,
    videos: List[Dict[str, Any]],
    *,
    new_privacy: str,
    filter_privacy: str | None = None,
    dry_run: bool = False,
    sleep_seconds: float = 0.5,
    progress_cb: Callable[[int, int, Dict[str, Any], str], None] | None = None,
    budget=None,
) -> Dict[str, int]:
    """Bulk-update privacy for eligible videos.

    This is prompt-free and intended to be called by CLI/GUI wrappers.
    Skips videos marked as unlisted/draft (those generally need Studio workflows).
    """
    if new_privacy not in ("public", "private", "unlisted"):
        raise ValueError("new_privacy must be one of: public, private, unlisted")

    if filter_privacy and filter_privacy != "all":
        targets = [v for v in videos if v.get("privacy") == filter_privacy]
    else:
        targets = list(videos)

    skipped = [v for v in targets if v.get("is_unlisted") or v.get("is_draft")]
    targets = [v for v in targets if not v.get("is_unlisted") and not v.get("is_draft")]

    updated = 0
    errors = 0
    total = len(targets)

    import time as _time

    budget = budget or RequestBudget.start(180)
    for i, v in enumerate(targets, 1):
        budget.check()
        if progress_cb:
            progress_cb(i, total, v, "starting")

        if dry_run:
            if progress_cb:
                progress_cb(i, total, v, "dry_run")
            updated += 1
            continue

        try:
            ok = push_metadata_update(
                youtube,
                v["youtube_id"],
                v.get("title", ""),
                v.get("description", ""),
                "",
                privacy=new_privacy,
                changed={"privacy"}, budget=budget, raise_errors=True,
            )
            if ok:
                v["privacy"] = new_privacy
                updated += 1
                if progress_cb:
                    progress_cb(i, total, v, "updated")
            else:
                errors += 1
                if progress_cb:
                    progress_cb(i, total, v, "failed")
        except Exception:
            errors += 1
            if progress_cb:
                progress_cb(i, total, v, "error")

        if sleep_seconds:
            _time.sleep(sleep_seconds)

    return {
        "total": len(videos),
        "eligible": total,
        "updated": updated,
        "errors": errors,
        "skipped": len(skipped),
    }
