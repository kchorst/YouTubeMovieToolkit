import os
import sys
import hashlib
import json
import argparse
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from cot_core.file_lock import file_lock
from cot_core.last_run_utils import write_json_atomic
from cot_core.media_selections import is_generated_movie, read_exclusions, normalize_exclusion, report_skipped_media
from cot_core.media_timestamps import VideoProbeError, probe_video
from cot_core.media_prep_stop import MediaPrepStop
from cot_core.media_prep_terminal import ANALYSIS_WARNING_PREFIX
from cot_core.movie_artifact import OutputTransaction, validate_movie
from cot_core.process_utils import ProcessStopped, ProcessTimedOut, run_process


try:
    import cot_config as cfg
    cfg.load(gui_mode=True)
except Exception:
    cfg = None


EXCLUDE_DIR_NAME = "Exclude"
COT_DIR_NAME = ".cot"
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm"}
DEFAULT_FLIPBOOK_SECONDS = 8.0
DEFAULT_FLIPBOOK_FPS = 30.0
CACHE_VERSION = 2


class MediaChangedError(ValueError):
    """The bytes could not be verified against an unchanged source."""


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _safe_relpath(path: str, root: str) -> str:
    try:
        return os.path.relpath(path, root)
    except Exception:
        return path


def _ensure_dir(p: str) -> None:
    os.makedirs(p, exist_ok=True)


def _iter_video_files(project_root: str) -> List[str]:
    files = []
    for current, dirs, names in os.walk(project_root):
        dirs[:] = [name for name in dirs if name.casefold() != "exclude" and not name.startswith(".")]
        files.extend(os.path.join(current, name) for name in names
                     if Path(name).suffix.casefold() in VIDEO_EXTS and not is_generated_movie(name)
                     and os.path.isfile(os.path.join(current, name)))
    return sorted(files, key=lambda path: (normalize_exclusion(_safe_relpath(path, project_root)), path))


def _find_ffmpeg() -> str:
    from cot_core.video_audio_core import find_ffmpeg
    return find_ffmpeg()


def _find_ffprobe(ffmpeg_path: str) -> str:
    from cot_core.video_audio_core import find_ffprobe
    result = find_ffprobe()
    if result != "ffprobe":
        return result
    sibling = Path(ffmpeg_path).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
    return str(sibling) if sibling.is_file() else result


def _state_path(project_root):
    return Path(project_root) / COT_DIR_NAME / "flipbook.json"


def _load_flipbook_state(project_root) -> dict:
    path = _state_path(project_root)
    if path.is_file():
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
            if (isinstance(state, dict) and state.get("version") == CACHE_VERSION
                    and isinstance(state.get("clips"), dict)):
                return state
        except (ValueError, OSError):
            pass
    # Older caches remain on disk. Their input bytes and timing cannot be
    # established, so normal preparation regenerates them from the originals.
    return {"version": CACHE_VERSION, "clips": {}}


def _file_stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _fingerprint(path, *, stop_event=None):
    digest = hashlib.sha256()
    # Windows can report different metadata through stat and fstat for an
    # unchanged file. Check the pathname and the open handle independently.
    path_before = _file_stamp(os.stat(path))
    with open(path, "rb") as stream:
        handle_before = _file_stamp(os.fstat(stream.fileno()))
        while block := stream.read(1024 * 1024):
            if stop_event is not None and stop_event.is_set():
                raise ProcessStopped()
            digest.update(block)
        if (handle_before != _file_stamp(os.fstat(stream.fileno()))
                or path_before != _file_stamp(os.stat(path))):
            raise MediaChangedError(f"Media changed while reading: {path}")
    return digest.hexdigest()


def _cache_path(project_root, source_name, digest, settings):
    identity = json.dumps([source_name, digest, settings], sort_keys=True, ensure_ascii=False)
    key = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return Path(project_root) / COT_DIR_NAME / "flipbook" / f"{key}__flipbook.mp4"


def indexed_flipbooks(project_root, *, stop_event=None, skipped_media=None):
    """Read only intact cache entries owned by a currently selected original."""
    root = Path(project_root).resolve()
    cache_root = root / COT_DIR_NAME / "flipbook"
    excluded = read_exclusions(project_root)
    entries = _load_flipbook_state(root)["clips"]
    for source in _iter_video_files(str(root)):
        rel = Path(source).relative_to(root).as_posix()
        row = entries.get(rel)
        if normalize_exclusion(rel) in excluded or not isinstance(row, dict):
            continue
        if not all(key in row for key in ("sha256", "output_sha256", "settings", "seconds", "dest")):
            continue
        resolved = _cache_path(root, rel, row["sha256"], row["settings"])
        if (not resolved.resolve().is_relative_to(cache_root)
                or row["dest"] != resolved.relative_to(root).as_posix() or not resolved.is_file()):
            continue
        try:
            if row["sha256"] != _fingerprint(source, stop_event=stop_event):
                continue
            if row["output_sha256"] != _fingerprint(resolved, stop_event=stop_event):
                continue
        except (MediaChangedError, OSError) as exc:
            if skipped_media is None:
                raise
            report_skipped_media(skipped_media, rel, str(exc))
            continue
        yield str(resolved), source, row


def _choose_project(root: str) -> Optional[str]:
    try:
        entries = [
            d for d in os.listdir(root)
            if os.path.isdir(os.path.join(root, d))
            and not d.startswith(".")
        ]
    except Exception as e:
        print(f"\n  ERROR: Could not list root folder: {e}\n")
        return None

    entries.sort(key=lambda s: s.lower())

    print("\n  Select a project folder:")
    for i, name in enumerate(entries[:60], 1):
        print(f"    {i:>2}. {name}")
    if len(entries) > 60:
        print(f"    ... ({len(entries) - 60} more)")

    while True:
        sel = input("\n  Enter number, or paste a folder name/path (Enter to cancel): ").strip()
        if not sel:
            return None

        if sel.isdigit():
            idx = int(sel)
            if 1 <= idx <= len(entries):
                return os.path.join(root, entries[idx - 1])
            print("  Invalid number.")
            continue

        if os.path.isabs(sel) and os.path.isdir(sel):
            return sel

        p = os.path.join(root, sel)
        if os.path.isdir(p):
            return p

        print("  Not found. Try again.")


def _prompt_float(prompt: str, default: float, *, min_value: float = 0.0, max_value: float = 10_000.0) -> float:
    while True:
        raw = input(f"{prompt} (default {default}): ").strip()
        if not raw:
            return float(default)
        try:
            v = float(raw)
        except Exception:
            print("  Please enter a number.")
            continue
        if v < min_value or v > max_value:
            print(f"  Please enter a value between {min_value} and {max_value}.")
            continue
        return v


def build_flipbook(
    *, ffmpeg: str, ffprobe: str, src: str, dest: str,
    out_sec: float, out_fps: float, width: int, height: int, overwrite: bool,
    dry_run: bool, stop_event=None, pause_event=None, source_duration=None,
) -> Tuple[bool, str]:
    if not 0.1 < out_sec <= 60 or not 0.1 < out_fps <= 60:
        return False, "invalid flipbook duration or frame rate"
    try:
        original_seconds = source_duration
        if original_seconds is None:
            original_seconds, _ = probe_video(src, ffprobe=ffprobe, stop_event=stop_event)
        duration = min(original_seconds, out_sec)
        speed = original_seconds / duration
        frames = max(1, round(duration * out_fps))
        if dry_run:
            return True, f"dry-run (speed={speed:.3f}x, frames={frames})"

        filters = (f"setpts=(PTS-STARTPTS)/{speed:.12f},fps={out_fps:.6f}:round=near,"
                   f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                   f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,format=yuv420p")
        with OutputTransaction(dest, overwrite=overwrite) as transaction:
            args = [ffmpeg, "-nostdin", "-v", "error", "-xerror", "-progress", "pipe:1", "-y", "-i", src, "-an",
                    "-vf", filters, "-frames:v", str(frames), "-c:v", "libx264",
                    "-preset", "veryfast", "-crf", "22", str(transaction.stage)]
            result = run_process(args, stop_event=stop_event, pause_event=pause_event)
            if result.returncode:
                return False, result.stderr.strip()[-1200:] or f"FFmpeg exit code {result.returncode}"
            validate_movie(transaction.stage, ffprobe=ffprobe, expected_duration=duration,
                           expected_audio=False, duration_tolerance=2 / out_fps, stop_event=stop_event)
            transaction.commit(stop_event=stop_event)
        return True, f"ok (speed={speed:.3f}x)"
    except ProcessStopped:
        raise
    except (OSError, ValueError) as exc:
        return False, str(exc)


def process_project(
    project_root: str, *, out_sec: float = DEFAULT_FLIPBOOK_SECONDS,
    out_fps: float = DEFAULT_FLIPBOOK_FPS, width: int, height: int, overwrite: bool,
    dry_run: bool, stop_event=None, pause_event=None, skipped_media=None,
) -> None:
    root = Path(project_root).resolve()
    ffmpeg = _find_ffmpeg()
    ffprobe = _find_ffprobe(ffmpeg)
    excluded = read_exclusions(str(root))
    settings = {"out_sec": float(out_sec), "out_fps": float(out_fps), "width": width, "height": height}
    clips = [path for path in _iter_video_files(str(root))
             if normalize_exclusion(_safe_relpath(path, str(root))) not in excluded]
    print(f"Preparing {len(clips)} selected video clip(s) in {root}", flush=True)
    if dry_run:
        unreadable = 0
        for path in clips:
            try:
                seconds, _ = probe_video(path, ffprobe=ffprobe, stop_event=stop_event)
            except (VideoProbeError, ProcessTimedOut) as exc:
                unreadable += 1
                print(f"  WARNING: {exc}", flush=True)
                continue
            print(f"  {_safe_relpath(path, str(root))}: {seconds:.2f}s → {min(seconds, out_sec):.2f}s", flush=True)
        if unreadable:
            print(
                f"{ANALYSIS_WARNING_PREFIX} {unreadable} of {len(clips)} selected clips could not be read. "
                "See the log for file paths. Restore the clips or use Review / Exclude Media before Apply.",
                flush=True,
            )
        return

    state_path = _state_path(root)
    with file_lock(state_path.with_suffix(".lock")):
        previous = _load_flipbook_state(root)["clips"]
        current = {}
        for path in clips:
            if stop_event is not None and stop_event.is_set():
                raise ProcessStopped()
            rel = Path(path).relative_to(root).as_posix()
            try:
                fingerprint = _fingerprint(path, stop_event=stop_event)
            except (MediaChangedError, OSError) as exc:
                if skipped_media is None:
                    raise
                report_skipped_media(skipped_media, rel, str(exc))
                continue
            destination = _cache_path(root, rel, fingerprint, settings)
            cache_root = root / COT_DIR_NAME / "flipbook"
            if not destination.resolve().is_relative_to(cache_root):
                raise ValueError(f"Flipbook cache is outside the project workspace: {destination}")
            target_rel = destination.relative_to(root).as_posix()
            known = previous.get(rel, {})
            cached = False
            if not overwrite and isinstance(known, dict) and known.get("dest") == target_rel and destination.is_file():
                try:
                    cached = known.get("output_sha256") == _fingerprint(destination, stop_event=stop_event)
                except (MediaChangedError, OSError):
                    if skipped_media is None:
                        raise
            if cached:
                current[rel] = known
                print(f"  {rel}: up to date", flush=True)
                continue
            try:
                seconds, _ = probe_video(path, ffprobe=ffprobe, stop_event=stop_event)
            except (VideoProbeError, ProcessTimedOut) as exc:
                if skipped_media is None:
                    raise
                report_skipped_media(skipped_media, rel, str(exc))
                continue
            ok, detail = build_flipbook(ffmpeg=ffmpeg, ffprobe=ffprobe, src=path, dest=str(destination),
                                        out_sec=out_sec, out_fps=out_fps, width=width, height=height,
                                        overwrite=True, dry_run=False, stop_event=stop_event,
                                        pause_event=pause_event, source_duration=seconds)
            if not ok:
                if skipped_media is None:
                    raise RuntimeError(f"Could not prepare flipbook for {rel}: {detail}")
                report_skipped_media(skipped_media, rel, f"Could not prepare flipbook: {detail}")
                continue
            try:
                if fingerprint != _fingerprint(path, stop_event=stop_event):
                    raise MediaChangedError(f"Original video changed during flipbook conversion: {rel}")
                output_hash = _fingerprint(destination, stop_event=stop_event)
            except (MediaChangedError, OSError) as exc:
                if skipped_media is None:
                    raise
                report_skipped_media(skipped_media, rel, str(exc))
                continue
            current[rel] = {"src": rel, "dest": target_rel, "sha256": fingerprint,
                            "output_sha256": output_hash,
                            "settings": settings, "seconds": min(seconds, out_sec)}
            print(f"  {rel}: {detail}", flush=True)
        if stop_event is not None and stop_event.is_set():
            raise ProcessStopped()
        write_json_atomic(str(state_path), {"version": CACHE_VERSION, "clips": current})


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Flipbook Clips — generate flipbook-summary MP4s from clips (default 8s @ 30fps).",
    )
    parser.add_argument("--root", default=None, help="Root pictures folder (defaults to PICTURES_DIR from cot_config.json, else ~/Pictures)")
    parser.add_argument("--project", default=None, help="Project folder name under --root, or an absolute path to a project folder")
    parser.add_argument("--out-sec", type=float, default=DEFAULT_FLIPBOOK_SECONDS, help="Maximum output duration per clip in seconds")
    parser.add_argument("--out-fps", type=float, default=DEFAULT_FLIPBOOK_FPS, help="Output playback FPS")
    parser.add_argument("--width", type=int, default=1920, help="Output width")
    parser.add_argument("--height", type=int, default=1080, help="Output height")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing flipbook MP4s")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be done, but do not run ffmpeg")
    args = parser.parse_args()

    default_root = ""
    if cfg is not None:
        try:
            default_root = cfg.get("PICTURES_DIR", "")
        except Exception:
            default_root = ""
    if not default_root:
        default_root = os.path.join(os.path.expanduser("~"), "Pictures")

    root = args.root or default_root

    is_tty = False
    try:
        is_tty = bool(getattr(sys.stdin, "isatty", lambda: False)())
    except Exception:
        is_tty = False

    out_sec = float(args.out_sec)
    out_sec_was_set = "--out-sec" in sys.argv
    out_fps = float(args.out_fps)
    out_fps_was_set = "--out-fps" in sys.argv
    if is_tty and (not out_fps_was_set):
        out_fps = _prompt_float("\n  Enter output FPS", out_fps, min_value=1.0, max_value=60.0)
    if is_tty and (not out_sec_was_set):
        out_sec = _prompt_float("  Enter output length (seconds)", out_sec, min_value=1.0, max_value=60.0)

    if not os.path.isabs(args.project or "") and not os.path.isdir(root):
        print(f"\n  ERROR: Folder not found: {root}")
        raise SystemExit(1)

    if args.project:
        project = args.project if os.path.isabs(args.project) else os.path.join(root, args.project)
        if not os.path.isdir(project):
            print(f"\n  ERROR: Project folder not found: {project}")
            raise SystemExit(1)
        process_project(
            project,
            out_sec=out_sec,
            out_fps=out_fps,
            width=args.width,
            height=args.height,
            overwrite=bool(args.overwrite),
            dry_run=bool(args.dry_run),
            stop_event=MediaPrepStop.from_environment(),
        )
        return

    if not is_tty:
        print("\n  ERROR: No TTY available for interactive prompts.")
        print("  Re-run with --project and optionally --root.")
        raise SystemExit(2)

    while True:
        project = _choose_project(root)
        if not project:
            print("\n  Cancelled.")
            return

        process_project(
            project,
            out_sec=out_sec,
            out_fps=out_fps,
            width=args.width,
            height=args.height,
            overwrite=bool(args.overwrite),
            dry_run=bool(args.dry_run),
            stop_event=MediaPrepStop.from_environment(),
        )

        again = input("\n  Run another project? (y/N): ").strip().lower()
        if again != "y":
            break


if __name__ == "__main__":
    try:
        main()
    except ProcessStopped:
        print("Flipbook preparation stopped.", flush=True)
        raise SystemExit(130)
    except VideoProbeError as exc:
        print(f"  ERROR: {exc}", file=sys.stderr, flush=True)
        print("  Restore the clip or use Review / Exclude Media before applying again.", file=sys.stderr, flush=True)
        raise SystemExit(1)
    except KeyboardInterrupt:
        print("\n\n  Cancelled.")
        raise SystemExit(1)
