"""Validate and publish complete media without exposing partial output files."""
from __future__ import annotations

import json
import math
import os
import subprocess
from pathlib import Path
import tempfile

from cot_core.file_lock import file_lock
from cot_core.process_utils import PROBE_TIMEOUT, ProcessStopped, run_process


def validate_movie(path, *, ffprobe="ffprobe", stop_event=None, expected_duration=None,
                   expected_audio=None, duration_tolerance=0.3, require_mp4=True):
    path = Path(path)
    if not path.is_file() or path.stat().st_size <= 0:
        raise ValueError(f"Movie was not created: {path}")
    args = [str(ffprobe), "-v", "error", "-show_entries",
            "format=duration,format_name:stream=codec_type", "-of", "json", str(path)]
    result = run_process(args, stop_event=stop_event, timeout_sec=PROBE_TIMEOUT,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise ValueError(f"Unusable movie {path.name}: {result.stderr.strip()[-1500:]}")
    try:
        payload = json.loads(result.stdout)
        duration = float(payload["format"]["duration"])
        formats = payload["format"]["format_name"].split(",")
        streams = {stream["codec_type"] for stream in payload["streams"]}
        if not math.isfinite(duration) or duration <= 0 or "video" not in streams:
            raise ValueError("missing duration or video stream")
        if require_mp4 and "mp4" not in formats:
            raise ValueError("expected an MP4 container")
        if expected_audio is not None and ("audio" in streams) != expected_audio:
            raise ValueError("audio stream does not match the requested operation")
        if expected_duration is not None and abs(duration - expected_duration) > duration_tolerance:
            raise ValueError(f"expected {expected_duration:.2f}s, completed {duration:.2f}s")
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Unusable movie {path.name}: {exc}") from exc
    return {"duration_sec": duration, "has_audio": "audio" in streams,
            "size_bytes": path.stat().st_size}


def _stamp(path):
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


class OutputTransaction:
    """Stage on the destination filesystem and publish a validated output atomically."""

    def __init__(self, destination, *, overwrite=False, unique=False):
        self.destination = Path(destination).absolute()
        self.overwrite = overwrite
        self.unique = unique
        self._original = _stamp(self.destination)
        self._scratch = None
        self.stage = None

    def __enter__(self):
        self.destination.parent.mkdir(parents=True, exist_ok=True)
        self._scratch = tempfile.TemporaryDirectory(
            prefix=".cot-render-", dir=self.destination.parent
        )
        self.stage = Path(self._scratch.name) / f"movie{self.destination.suffix}"
        return self

    def commit(self, *, stop_event=None):
        if stop_event is not None and stop_event.is_set():
            raise ProcessStopped()
        if self.overwrite and self._original is not None:
            with file_lock(self.destination.parent / ".cot-publish.lock"):
                if stop_event is not None and stop_event.is_set():
                    raise ProcessStopped()
                if self._original != _stamp(self.destination):
                    raise FileExistsError(f"Output changed during render: {self.destination}")
                os.replace(self.stage, self.destination)
            return str(self.destination)

        target = self.destination
        number = 2
        while True:
            if stop_event is not None and stop_event.is_set():
                raise ProcessStopped()
            try:
                if os.name == "nt":
                    os.rename(self.stage, target)  # Windows refuses existing destinations.
                else:
                    os.link(self.stage, target)  # Publish exclusively at the final name.
                return str(target)
            except FileExistsError:
                if not self.unique:
                    raise
                target = self.destination.with_name(
                    f"{self.destination.stem}_{number}{self.destination.suffix}"
                )
                number += 1

    def __exit__(self, exc_type, exc, traceback):
        self._scratch.cleanup()
