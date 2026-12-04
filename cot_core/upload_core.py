import os
import sys
import importlib
import json
from typing import Callable, Optional


def is_quota_error(error: Exception) -> bool:
    """Recognize YouTube's daily quota and upload-limit error reasons."""
    try:
        from googleapiclient.errors import HttpError
    except ImportError:
        return False
    if not isinstance(error, HttpError):
        return False
    try:
        data = json.loads(error.content)
    except (TypeError, ValueError, UnicodeDecodeError):
        return False
    if not isinstance(data, dict) or not isinstance(data.get("error"), dict):
        return False
    errors = data["error"].get("errors")
    if not isinstance(errors, list):
        return False
    return any(isinstance(item, dict) and item.get("reason") in {
        "quotaExceeded", "dailyLimitExceeded", "dailyLimitExceededUnreg", "uploadLimitExceeded"
    } for item in errors)


def _ensure_repo_root_on_path() -> str:
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    return repo_root


def show_status(*, reload_module: bool = True, log_cb: Optional[Callable[[str], None]] = None) -> None:
    _ensure_repo_root_on_path()

    if log_cb is not None:
        log_cb("Loading upload status...")

    import youtube_upload
    if reload_module:
        importlib.reload(youtube_upload)

    youtube_upload.show_status()


def show_quota_status(*, reload_module: bool = True, log_cb: Optional[Callable[[str], None]] = None) -> None:
    _ensure_repo_root_on_path()

    if log_cb is not None:
        log_cb("Loading quota status...")

    import youtube_upload
    if reload_module:
        importlib.reload(youtube_upload)

    youtube_upload.show_quota_status()


def run_uploads(
    *,
    dry_run: bool = False,
    reload_module: bool = True,
    log_cb: Optional[Callable[[str], None]] = None,
    selected_movies: Optional[list[str]] = None,
    privacy_override: Optional[str] = None,
    upload_options: Optional[dict] = None,
    cancel_event=None,
    approved_review=None,
    service=None,
    progress=None,
) -> dict:
    _ensure_repo_root_on_path()

    if log_cb is not None:
        log_cb("Starting selected uploads..." if not dry_run else "Previewing selected uploads...")

    import youtube_upload
    if reload_module:
        importlib.reload(youtube_upload)

    return youtube_upload.run_uploads(dry_run=dry_run, selected_movies=selected_movies,
                                      privacy_override=privacy_override, upload_options=upload_options,
                                      cancel_event=cancel_event, approved_review=approved_review,
                                      service=service, progress=progress)
