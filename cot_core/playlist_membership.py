"""Safe, ID-based YouTube playlist membership operations.

Playlist item IDs are not video IDs. Removing membership deletes playlist items
only; it never calls youtube.videos().delete(). Copy is the default. Moving adds
and verifies destination membership before deleting anything from source.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Iterable
from urllib.parse import parse_qs, urlparse

from cot_core.youtube_requests import RequestBudget, mutation_may_have_succeeded


@dataclass(frozen=True)
class PlaylistVideo:
    video_id: str
    title: str
    item_id: str = ""  # playlistItems.id, REQUIRED for removal


@dataclass(frozen=True)
class MembershipOutcome:
    action: str
    playlist_id: str
    video_id: str
    item_id: str
    status: str
    detail: str = ""


@dataclass
class MutationReport:
    operation: str
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failures: dict[str, str] = field(default_factory=dict)
    cancelled: bool = False
    outcomes: list[MembershipOutcome] = field(default_factory=list)

    @property
    def refresh_needed(self) -> bool:
        return any(item.status in {"confirmed", "unknown"} for item in self.outcomes)

    def summary(self) -> str:
        message = (f"{self.operation}: {len(self.added)} added, {len(self.removed)} removed, "
                   f"{len(self.skipped)} already present/skipped, {len(self.failures)} failed")
        uncertain = sum(item.status == "unknown" for item in self.outcomes)
        if uncertain:
            message += f"; {uncertain} unconfirmed write(s), refresh before retrying"
        return message + ("; stopped" if self.cancelled else "")


def parse_video_id(raw: str) -> str:
    text = (raw or "").strip()
    if re.fullmatch(r"[\w-]{11}", text):
        return text
    try:
        url = urlparse(text)
        host = (url.hostname or "").lower()
        if host in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
            match = (parse_qs(url.query).get("v") or [""])[0]
            if not match and url.path.startswith("/shorts/"):
                match = url.path.split("/")[2]
            if not match and url.path.startswith("/live/"):
                match = url.path.split("/")[2]
        elif host in {"youtu.be", "www.youtu.be"}:
            match = url.path.strip("/").split("/")[0]
        else:
            match = ""
        return match if re.fullmatch(r"[\w-]{11}", match) else ""
    except ValueError:
        return ""


def playlist_videos(youtube, playlist_id: str, *, stop_event=None, budget=None) -> list[PlaylistVideo]:
    if not playlist_id:
        raise ValueError("Choose an existing playlist")
    budget = budget or RequestBudget.start(120, stop_event)
    results = []
    token = None
    seen_tokens = set()
    while True:
        response = budget.read(youtube.playlistItems().list(
            part="snippet,contentDetails", playlistId=playlist_id,
            maxResults=50, pageToken=token,
        ))
        for row in response.get("items", []):
            sn = row.get("snippet") or {}
            vid = ((sn.get("resourceId") or {}).get("videoId")
                   or (row.get("contentDetails") or {}).get("videoId") or "")
            if vid:
                results.append(PlaylistVideo(
                    video_id=vid,
                    title=sn.get("title") or vid,
                    item_id=row.get("id") or "",
                ))
        token = response.get("nextPageToken")
        if not token:
            break
        if token in seen_tokens:
            raise RuntimeError("YouTube repeated a playlist page token. Refresh the playlist before making changes.")
        seen_tokens.add(token)
    return results


def _apply_membership_write(budget, report, request, *, action, playlist_id,
                            video_id, item_id=""):
    budget.check()
    try:
        response = request.execute()
        if action == "add":
            item_id = (response or {}).get("id", "")
            if not item_id:
                # The request was sent successfully, but membership must be read back.
                raise OSError("YouTube did not confirm the new playlist item ID")
    except Exception as exc:
        status = "unknown" if mutation_may_have_succeeded(exc) else "failed"
        report.outcomes.append(MembershipOutcome(action, playlist_id, video_id,
                                                 item_id, status, str(exc)))
        if status == "unknown":
            raise RuntimeError(f"{action.title()} outcome uncertain for {video_id}; refresh before retrying") from exc
        raise
    report.outcomes.append(MembershipOutcome(action, playlist_id, video_id, item_id, "confirmed"))


def manage_videos(youtube, *, operation: str, video_ids: Iterable[str],
                  destination_id: str = "", source_id: str = "", stop_event=None,
                  progress: Callable[[str], None] | None = None, budget=None) -> MutationReport:
    """Mutate membership via playlist item IDs, recording each acknowledged write."""
    if operation not in {"add", "copy", "move", "remove"}:
        raise ValueError("Invalid playlist action")
    ids = list(dict.fromkeys(v for v in video_ids if v))
    if not ids:
        raise ValueError("Select at least one video")
    if operation != "remove" and not destination_id:
        raise ValueError("Choose a destination playlist")
    if operation in {"remove", "move", "copy"} and not source_id:
        raise ValueError("Choose a source playlist")
    if operation == "move" and source_id == destination_id:
        raise ValueError("Source and destination must differ")

    report = MutationReport(operation=operation)
    budget = budget or RequestBudget.start(300, stop_event)
    try:
        source = (playlist_videos(youtube, source_id, budget=budget)
                  if operation != "add" else [])
        destination = (playlist_videos(youtube, destination_id, budget=budget)
                       if operation != "remove" else [])
    except InterruptedError:
        report.cancelled = True
        return report

    source_by_id = {}
    for row in source:
        source_by_id.setdefault(row.video_id, []).append(row)
    dest_ids = {row.video_id for row in destination}

    for vid in ids:
        try:
            budget.check()
            if progress:
                progress(vid)
            memberships = source_by_id.get(vid, [])
            if operation != "add" and not memberships:
                report.skipped.append(vid)
                continue
            if operation != "remove":
                if vid in dest_ids:
                    report.skipped.append(vid)
                else:
                    request = youtube.playlistItems().insert(part="snippet", body={
                        "snippet": {"playlistId": destination_id,
                                    "resourceId": {"kind": "youtube#video", "videoId": vid}}
                    })
                    _apply_membership_write(budget, report, request, action="add",
                                            playlist_id=destination_id, video_id=vid)
                    report.added.append(vid)
                    dest_ids.add(vid)
            if operation == "move":
                confirmed = playlist_videos(youtube, destination_id, budget=budget)
                if vid not in {item.video_id for item in confirmed}:
                    raise RuntimeError("Destination membership could not be verified; source preserved")
            if operation in {"move", "remove"}:
                if any(not row.item_id for row in memberships):
                    raise RuntimeError("Playlist item ID unavailable; source preserved")
                for item_id in dict.fromkeys(row.item_id for row in memberships):
                    request = youtube.playlistItems().delete(id=item_id)
                    _apply_membership_write(budget, report, request, action="remove",
                                            playlist_id=source_id, video_id=vid, item_id=item_id)
                    if vid not in report.removed:
                        report.removed.append(vid)
            budget.check()
        except InterruptedError:
            report.cancelled = True
            break
        except TimeoutError as exc:
            report.failures[vid] = str(exc)
            break
        except Exception as exc:
            report.failures[vid] = str(exc)
    return report


def rename_playlist(youtube, *, playlist_id, expected_title, new_title, budget=None):
    """Rename one owned playlist and verify its exact ID and updated title."""
    title = new_title.strip()
    if not playlist_id or not title or len(title) > 150:
        raise ValueError("Choose a playlist and enter a title of 1–150 characters")
    budget = budget or RequestBudget.start(120)
    channels = budget.read(youtube.channels().list(part="id", mine=True))
    owned_ids = {row.get("id") for row in channels.get("items", [])}

    def read_playlist():
        data = budget.read(youtube.playlists().list(part="snippet", id=playlist_id))
        return next((row.get("snippet") or {} for row in data.get("items", [])
                     if row.get("id") == playlist_id), {})

    existing = read_playlist()
    if not existing.get("channelId") or existing["channelId"] not in owned_ids:
        raise PermissionError("The connected channel does not own this playlist.")
    if existing.get("title") != expected_title:
        raise RuntimeError("The playlist title changed. Refresh and confirm the rename again.")
    if title == existing["title"]:
        return title
    # The update resource replaces writable snippet fields. Preserve those
    # independently of status/localizations, which are outside part=snippet.
    snippet = {key: existing[key] for key in ("description", "defaultLanguage") if key in existing}
    snippet["title"] = title
    try:
        acknowledgement = budget.mutate(youtube.playlists().update(
            part="snippet", body={"id": playlist_id, "snippet": snippet}))
    except Exception as exc:
        if mutation_may_have_succeeded(exc):
            raise RuntimeError("Rename outcome uncertain. Refresh playlists before trying again.") from exc
        raise
    if not acknowledgement or acknowledgement.get("id") != playlist_id:
        raise RuntimeError("YouTube did not acknowledge the requested playlist ID. Refresh to check its title.")
    try:
        actual = read_playlist()
    except Exception as exc:
        raise RuntimeError("Rename acknowledged. Refresh playlists to verify the title before retrying.") from exc
    if actual.get("title") != title:
        raise RuntimeError("Rename acknowledged, but the new title is not yet visible. Refresh to verify.")
    return title


@dataclass
class MultiPlaylistReport:
    destination_reports: dict[str, MutationReport] = field(default_factory=dict)
    cancelled: bool = False

    @property
    def added(self) -> int:
        return sum(len(report.added) for report in self.destination_reports.values())

    @property
    def skipped(self) -> int:
        return sum(len(report.skipped) for report in self.destination_reports.values())

    @property
    def refresh_needed(self) -> bool:
        return any(report.refresh_needed for report in self.destination_reports.values())

    @property
    def failures(self) -> dict[tuple[str, str], str]:
        return {(pid, vid): reason for pid, report in self.destination_reports.items()
                for vid, reason in report.failures.items()}


def add_videos_to_playlists(youtube, *, video_ids: Iterable[str], playlist_ids: Iterable[str],
                            stop_event=None, progress: Callable[[str, str], None] | None = None, budget=None
                            ) -> MultiPlaylistReport:
    """Assign many uploaded videos to many playlists; never remove memberships.

    Every destination uses actual YouTube playlist IDs. Destination duplicates are
    skipped, and failures are reported by (playlist_id, video_id) for clarity.
    """
    vids = list(dict.fromkeys(v for v in video_ids if v))
    pids = list(dict.fromkeys(p for p in playlist_ids if p))
    if not vids or not pids:
        raise ValueError("Select at least one video and at least one destination playlist")
    result = MultiPlaylistReport()
    budget = budget or RequestBudget.start(300, stop_event)
    for pid in pids:
        if stop_event is not None and stop_event.is_set():
            result.cancelled = True
            break
        try:
            outcome = manage_videos(
                youtube, operation="add", video_ids=vids, destination_id=pid,
                stop_event=stop_event, budget=budget,
                progress=(lambda vid, dest=pid: progress(dest, vid)) if progress else None,
            )
        except Exception as exc:
            # A destination fetch may fail before manage_videos reaches its
            # per-video loop. Preserve successes at other destinations.
            outcome = MutationReport(operation="add", failures={vid: str(exc) for vid in vids})
        result.destination_reports[pid] = outcome
        result.cancelled = result.cancelled or outcome.cancelled
    return result
