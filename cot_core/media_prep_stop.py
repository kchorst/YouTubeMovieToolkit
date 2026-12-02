"""Cooperative stop signal for the separate Media Prep processes."""
import os
from pathlib import Path
import time


class MediaPrepStop:
    def __init__(self, marker):
        self.marker = Path(marker)

    @classmethod
    def from_environment(cls):
        path = os.environ.get("COT_MEDIA_PREP_STOP_FILE")
        return cls(path) if path else None

    def is_set(self):
        return self.marker.exists()

    def wait(self, timeout):
        deadline = time.monotonic() + timeout
        while not self.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            time.sleep(min(remaining, 0.05))
        return True
