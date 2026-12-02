"""Bind visible upload approval to the exact files and metadata sent."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import tempfile
from time import monotonic

from cot_core.upload_identity import normal_path
from cot_core.upload_options import apply_upload_options, yes_no
from cot_core.upload_selection import PRIVACY_VALUES, normalize_movie, pending_items


class UploadStopped(RuntimeError):
    """The operator asked to stop before the next step."""


def check_upload_deadline(cancel_event=None, deadline=None):
    if cancel_event is not None and cancel_event.is_set():
        raise UploadStopped("Stop requested.")
    if deadline is not None and monotonic() >= deadline:
        raise TimeoutError("The upload operation reached its time limit.")


def remaining_time(deadline, limit):
    return limit if deadline is None else max(0.1, min(limit, deadline - monotonic()))


def _row_snapshot(row):
    return json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _read_digest(path, *, output=None, cancel_event=None, deadline=None):
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        while True:
            check_upload_deadline(cancel_event, deadline)
            block = source.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
            if output is not None:
                output.write(block)
    return digest.hexdigest()


@dataclass(frozen=True)
class ReviewedMovie:
    movie_id: str
    path: str
    source: str
    row_snapshot: str
    effective_snapshot: str
    asset_sha256: str
    thumbnail_sha256: str = ""

    @property
    def row(self):
        return json.loads(self.effective_snapshot)


@dataclass(frozen=True)
class UploadReview:
    channel_id: str
    channel_title: str
    configured_channel: str
    csv_path: str
    history_path: str
    movies: tuple[ReviewedMovie, ...]

    @property
    def digest(self):
        snapshot = _row_snapshot({
            "channel_id": self.channel_id,
            "configured_channel": self.configured_channel,
            "csv_path": self.csv_path,
            "history_path": self.history_path,
            "movies": [vars(movie) for movie in self.movies],
        })
        return hashlib.sha256(snapshot.encode("utf-8")).hexdigest()


def build_upload_review(*, csv_path, history_path, history, selections, visibility=None,
                        upload_options=None, paid_default=False, channel_id="", channel_title="",
                        configured_channel="", shown_rows=None, cancel_event=None, deadline=None):
    """Select once from current eligible rows and fingerprint before final approval."""
    if visibility is not None and visibility not in PRIVACY_VALUES:
        raise ValueError("Choose Private, Unlisted, or Public.")
    items = pending_items(csv_path, history)
    by_path = {normalize_movie(item["movie"]): item for item in items}
    paths = [normalize_movie(path) for path in selections] if selections is not None else list(by_path)
    if not paths or len(paths) != len(set(paths)):
        raise ValueError("Select at least one eligible movie and resolve duplicate selections.")
    reviewed = []
    from cot_core.metadata_validation import validate_metadata_fields
    for path in paths:
        check_upload_deadline(cancel_event, deadline)
        item = by_path.get(path)
        if item is None:
            raise ValueError("The selected MP4 is unavailable or no longer eligible. Refresh and review: " + path)
        row = item["row"]
        if shown_rows is not None and shown_rows.get(path) != row:
            raise ValueError("Saved metadata changed since the list was shown. Refresh and review: " + path)
        effective = apply_upload_options(row, upload_options) if upload_options is not None else row.copy()
        if visibility is not None:
            effective["privacy"] = visibility
        effective["privacy"] = effective.get("privacy") or "private"
        if effective["privacy"] not in PRIVACY_VALUES:
            raise ValueError("Choose a valid visibility for " + path)
        title, description, tags = validate_metadata_fields(
            effective.get("title"), effective.get("description") or "", effective.get("tags") or "")
        effective.update(title=title, description=description, tags=tags)
        for field, default in (("made_for_kids", False), ("contains_synthetic_media", False),
                               ("paid_promotion", paid_default), ("embeddable", True), ("public_stats", True)):
            effective[field] = "yes" if yes_no(effective.get(field), default=default) else "no"
        if not effective.get("license"):
            effective["license"] = "youtube"
        if effective["license"] not in {"youtube", "creativeCommon"}:
            raise ValueError("Choose a valid license for " + path)
        if not effective.get("category"):
            effective["category"] = "19"
        source = normal_path(row.get("source_folder"))
        thumbnail = effective.get("thumbnail") or ""
        thumbnail_digest = (_read_digest(thumbnail, cancel_event=cancel_event, deadline=deadline)
                            if os.path.isfile(thumbnail) else "")
        reviewed.append(ReviewedMovie(item["movie_id"], path, source, _row_snapshot(row),
            _row_snapshot(effective), _read_digest(path, cancel_event=cancel_event, deadline=deadline),
            thumbnail_digest))
    return UploadReview(channel_id, channel_title, configured_channel, normal_path(csv_path),
                        normal_path(history_path), tuple(reviewed))


def verify_review_rows(review, history, *, movies=None):
    """Reject CSV, readiness, priority or source changes since review."""
    items = {item["movie_id"]: item for item in pending_items(review.csv_path, history)}
    for movie in (review.movies if movies is None else movies):
        item = items.get(movie.movie_id)
        if (item is None or normalize_movie(item["movie"]) != movie.path
                or normal_path(item["row"].get("source_folder")) != movie.source
                or _row_snapshot(item["row"]) != movie.row_snapshot):
            raise ValueError("Saved metadata or the selected MP4 changed after review. Review again: " + movie.path)


@contextmanager
def _verified_copy(source, expected_digest, *, suffix, label, cancel_event=None, deadline=None):
    with tempfile.TemporaryDirectory(prefix="cot-upload-") as folder:
        path = Path(folder) / ("reviewed" + suffix)
        with path.open("wb") as stream:
            digest = _read_digest(source, output=stream, cancel_event=cancel_event, deadline=deadline)
        if digest != expected_digest:
            raise ValueError(f"{label} content changed after review. Review again: {source}")
        yield path


@contextmanager
def staged_upload(movie, *, cancel_event=None, deadline=None):
    """Validate and stream the immutable copy of the approved movie."""
    from cot_core.movie_artifact import validate_movie
    from cot_core.video_audio_core import find_ffprobe

    with _verified_copy(movie.path, movie.asset_sha256, suffix=".mp4", label="MP4",
                        cancel_event=cancel_event, deadline=deadline) as path:
        validate_movie(path, ffprobe=find_ffprobe(), stop_event=cancel_event)
        check_upload_deadline(cancel_event, deadline)
        with path.open("rb") as stream:
            yield stream


@contextmanager
def staged_thumbnail(movie, *, cancel_event=None, deadline=None):
    source = movie.row["thumbnail"]
    with _verified_copy(source, movie.thumbnail_sha256, suffix=Path(source).suffix, label="Thumbnail",
                        cancel_event=cancel_event, deadline=deadline) as path:
        yield str(path)


def format_review(review):
    lines = [f"Channel: {review.channel_title} ({review.channel_id})" if review.channel_id
             else "Dry run — no YouTube connection", ""]
    for movie in review.movies:
        row = movie.row
        lines.extend([
            f"MP4: {movie.path}",
            f"Source: {movie.source or '(no source folder linked)'}",
            f"Title: {row['title']}",
            f"Description: {row.get('description') or ''}",
            f"Tags: {row.get('tags') or ''}",
            f"Visibility: {row['privacy'].upper()} | Category: {row['category']} | License: {row['license']}",
            f"Made for kids: {row['made_for_kids']} | Altered content: {row['contains_synthetic_media']}"
            f" | Paid promotion: {row['paid_promotion']}",
            f"Embedding: {row['embeddable']} | Public stats: {row['public_stats']}",
            f"Thumbnail: {row['thumbnail'] if movie.thumbnail_sha256 else '(none available)'}",
            f"SHA-256: {movie.asset_sha256}",
            "",
        ])
    return "\n".join(lines)
