"""Atomic JSON diagnostics and persistent last-run records for toolkit operations."""
from __future__ import annotations

import json
import os
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any, Dict, Optional


def write_json_atomic(path: str, payload: Any, *, log_path: Optional[str] = None) -> None:
    """Write a complete UTF-8 JSON document without leaving truncated files on failure."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", suffix=".tmp", prefix=".cot_", dir=str(target.parent), delete=False) as stream:
            tmp_name = stream.name
            json.dump(payload, stream, ensure_ascii=False, indent=2, default=str)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_name, target)
    finally:
        if tmp_name and os.path.exists(tmp_name):
            os.unlink(tmp_name)


class LastRunArtifact:
    """Track one operation's inputs, outputs and result for diagnostics."""

    def __init__(self, *, path: str, tool: str, inputs: Optional[Dict[str, Any]] = None, log_path: Optional[str] = None):
        self.path = path
        self.log_path = log_path
        self.data: Dict[str, Any] = {
            "tool": tool,
            "inputs": dict(inputs or {}),
            "outputs": {},
            "status": "running",
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        self._save()

    def _save(self) -> None:
        write_json_atomic(self.path, self.data, log_path=self.log_path)

    def set_output(self, key: str, value: Any) -> None:
        self.data["outputs"][str(key)] = value
        self._save()

    def finish(self, *, ok: bool, return_code: Optional[int] = None) -> None:
        self.data["status"] = "success" if ok else "failed"
        self.data["ok"] = bool(ok)
        self.data["return_code"] = return_code
        self.data["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        self._save()

    def fail(self, exc: BaseException) -> None:
        self.data["error"] = str(exc)
        self.data["exception_type"] = type(exc).__name__
        self.data["traceback"] = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        self.finish(ok=False)
