"""Exact source and validated movie identity for completed batch results."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os

from cot_core.movie_artifact import validate_movie
from cot_core.video_audio_core import find_ffprobe


def _canonical(path):
    return os.path.normcase(os.path.realpath(path))


def _file_stamp(path):
    stat = os.stat(path)
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _movie_digest(path, expected_stamp):
    with open(path, "rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    if _file_stamp(path) != expected_stamp:
        raise ValueError("The finished movie changed while it was being checked.")
    return digest


@dataclass
class BatchMovie:
    source: str
    movie: str
    file_stamp: tuple[int, ...]
    sha256: str
    metadata_saved: bool = False
    approved: bool = False
    skipped_files: tuple[str, ...] = ()


class BatchMovieRegistry:
    def __init__(self, backlog_root):
        self.root = _canonical(backlog_root)
        if not os.path.isdir(self.root):
            raise FileNotFoundError(backlog_root)
        self.completed: list[BatchMovie] = []

    def add_completed(self, source, movie, *, skipped_files=()):
        source = _canonical(source)
        movie = _canonical(movie)
        if not os.path.isdir(source):
            raise FileNotFoundError("Source folder does not exist: " + source)
        if source == self.root or not source.startswith(self.root.rstrip(os.sep) + os.sep):
            raise ValueError("Batch movie source must be a child project, not the backlog parent")
        if not movie.lower().endswith(".mp4") or not os.path.isfile(movie):
            raise ValueError("Batch movie must have a completed MP4: " + movie)
        if any(entry.movie == movie for entry in self.completed):
            raise ValueError("Output MP4 belongs to more than one batch entry: " + movie)
        stamp = _file_stamp(movie)
        validate_movie(movie, ffprobe=find_ffprobe())
        digest = _movie_digest(movie, stamp)
        self.completed.append(BatchMovie(source=source, movie=movie, file_stamp=stamp, sha256=digest,
                                         skipped_files=tuple(skipped_files)))

    def selected(self, index):
        return self.completed[index]

    def _confirm_movie(self, row, *, verify_bytes=False):
        try:
            unchanged = _file_stamp(row.movie) == row.file_stamp
            if unchanged and verify_bytes:
                unchanged = _movie_digest(row.movie, row.file_stamp) == row.sha256
        except (OSError, ValueError):
            unchanged = False
        if not unchanged:
            row.metadata_saved = False
            row.approved = False
            raise ValueError("The finished movie changed or is unavailable. Review the new output separately: "
                             + row.movie)

    def mark_saved(self, index, confirmed_movie, *, confirmed_source=None):
        row = self.selected(index)
        if _canonical(confirmed_movie) != row.movie:
            raise ValueError("Saved metadata refers to a different MP4")
        if confirmed_source is not None and _canonical(confirmed_source) != row.source:
            raise ValueError("Saved metadata refers to a different source folder")
        self._confirm_movie(row)
        row.metadata_saved = True
        row.approved = False

    def approve(self, index, approved=True):
        row = self.selected(index)
        if approved:
            self._confirm_movie(row)
            if not row.metadata_saved:
                raise ValueError("Save and review metadata for this movie before approval")
        row.approved = bool(approved)

    def approved_paths(self):
        paths = []
        for row in self.completed:
            if row.approved and row.metadata_saved:
                self._confirm_movie(row, verify_bytes=True)
                paths.append(row.movie)
        return paths
