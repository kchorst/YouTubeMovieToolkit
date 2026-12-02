"""Resolve capture chronology consistently for original photos and clips."""
from datetime import datetime
import json
import math
import os
from pathlib import Path
import re

from cot_core.image_support import exif_capture_timestamp
from cot_core.process_utils import PROBE_TIMEOUT, run_process


class VideoProbeError(ValueError):
    """A selected clip could not be read or has no usable video duration."""


def media_timestamp(path, *, image=False, creation_time=None):
    """Prefer a camera filename, then embedded capture time, then modification time.

    Offset-aware metadata stays absolute. Camera filenames and metadata without
    a timezone are interpreted in the machine's local timezone.
    """
    name_stamp = re.search(r"(?<!\d)(\d{8})[_-]?(\d{6})(?!\d)", Path(path).stem)
    if name_stamp:
        try:
            return datetime.strptime("".join(name_stamp.groups()), "%Y%m%d%H%M%S").timestamp(), "filename"
        except ValueError:
            pass
    if image:
        try:
            capture = exif_capture_timestamp(path)
        except (OSError, ValueError):
            capture = None
        if capture is not None:
            return capture, "exif"
    elif creation_time:
        try:
            return datetime.fromisoformat(creation_time.replace("Z", "+00:00")).timestamp(), "container"
        except (ValueError, AttributeError, OverflowError):
            pass
    return os.path.getmtime(path), "mtime"


def probe_video(path, *, ffprobe, stop_event=None):
    """Return video duration and capture tag, with an explicit unreadable-input error."""
    command = [ffprobe, "-v", "error", "-select_streams", "v:0",
               "-show_entries", "stream=duration:stream_tags=creation_time:format=duration:format_tags=creation_time",
               "-of", "json", os.fspath(path)]
    result = run_process(command, stop_event=stop_event, timeout_sec=PROBE_TIMEOUT)
    if result.returncode != 0:
        raise VideoProbeError(f"Cannot read selected video {path}: {result.stderr.strip()[-800:]}")
    try:
        data = json.loads(result.stdout)
        video = data["streams"][0]
        container = data.get("format", {})
        seconds = video.get("duration")
        if seconds in (None, "N/A"):
            seconds = container.get("duration")
        duration = float(seconds)
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("Invalid duration")
    except (ValueError, TypeError, IndexError, KeyError) as exc:
        raise VideoProbeError(f"Cannot determine video duration for {path}") from exc
    created = video.get("tags", {}).get("creation_time") or container.get("tags", {}).get("creation_time")
    return duration, created
