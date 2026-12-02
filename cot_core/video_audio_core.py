from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from cot_core.media_timestamps import probe_video
from cot_core.movie_artifact import OutputTransaction, validate_movie
from cot_core.process_utils import PROBE_TIMEOUT, ProcessStopped, run_process

AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".avi", ".mkv"}
OUTPUT_SUFFIX = "_with_audio"


def _load_config_value(key: str, default: str = "") -> str:
    try:
        import cot_config as cfg
        cfg.load(gui_mode=True)
        value = cfg.get(key, default)
        return str(value or default)
    except Exception:
        return default


def find_ffmpeg() -> str:
    configured = _load_config_value("FFMPEG", "")
    if configured and os.path.isfile(configured):
        return configured
    return configured or "ffmpeg"


def find_ffprobe() -> str:
    configured = _load_config_value("FFPROBE", "")
    if configured and os.path.isfile(configured):
        return configured
    ffmpeg = find_ffmpeg()
    if ffmpeg and ffmpeg.lower().endswith("ffmpeg.exe"):
        candidate = os.path.join(os.path.dirname(ffmpeg), "ffprobe.exe")
        if os.path.isfile(candidate):
            return candidate
    return configured or "ffprobe"


def is_audio_file(path: str | os.PathLike[str]) -> bool:
    return Path(path).suffix.lower() in AUDIO_EXTS and Path(path).is_file()


def is_video_file(path: str | os.PathLike[str]) -> bool:
    return Path(path).suffix.lower() in VIDEO_EXTS and Path(path).is_file()


def list_audio_files(folder: str | os.PathLike[str], recursive: bool = False) -> list[str]:
    root = Path(folder)
    if not root.is_dir():
        return []
    iterator: Iterable[Path] = root.rglob("*") if recursive else root.iterdir()
    files = [str(p) for p in iterator if p.is_file() and p.suffix.lower() in AUDIO_EXTS]
    return sorted(files, key=lambda p: (Path(p).stem.lower(), Path(p).suffix.lower()))


def list_video_files(folder: str | os.PathLike[str], recursive: bool = False,
                     include_processed: bool = False) -> list[str]:
    root = Path(folder)
    if not root.is_dir():
        return []
    iterator: Iterable[Path] = root.rglob("*") if recursive else root.iterdir()
    files = []
    for p in iterator:
        if not p.is_file() or p.suffix.lower() not in VIDEO_EXTS:
            continue
        stem = p.stem.lower()
        if stem.endswith("_no_audio"):
            continue
        if not include_processed and (stem.endswith("_with_audio") or stem.endswith("_music")):
            continue
        files.append(str(p))
    return sorted(files, key=lambda p: Path(p).name.lower())


def detect_audio_for_folder(folder: str | os.PathLike[str]) -> Optional[str]:
    files = list_audio_files(folder, recursive=False)
    return files[0] if files else None


def detect_audio_for_video(video_path: str | os.PathLike[str]) -> Optional[str]:
    video = Path(video_path)
    if not video.is_file():
        return None
    folder = video.parent
    stem = video.stem.lower()
    candidates = list_audio_files(folder, recursive=False)
    if not candidates:
        return None
    for ap in candidates:
        if Path(ap).stem.lower() == stem:
            return ap
    return candidates[0]


def default_output_path(video_path: str | os.PathLike[str], output_dir: str | os.PathLike[str] | None = None) -> str:
    video = Path(video_path)
    folder = Path(output_dir) if output_dir else video.parent
    folder.mkdir(parents=True, exist_ok=True)
    return str(folder / f"{video.stem}{OUTPUT_SUFFIX}.mp4")


def avoid_overwrite(path: str | os.PathLike[str]) -> str:
    p = Path(path)
    if not p.exists():
        return str(p)
    base = p.with_suffix("")
    suffix = p.suffix or ".mp4"
    i = 1
    while True:
        candidate = Path(f"{base}_{i}{suffix}")
        if not candidate.exists():
            return str(candidate)
        i += 1


def probe_duration_sec(path: str | os.PathLike[str], ffprobe: str | None = None) -> Optional[float]:
    """Return the container duration used by previews and media tests."""
    cmd = [ffprobe or find_ffprobe(), "-v", "error", "-show_entries", "format=duration",
           "-of", "default=noprint_wrappers=1:nokey=1", str(path)]
    try:
        result = run_process(cmd, timeout_sec=PROBE_TIMEOUT)
        return float(result.stdout.strip()) if result.returncode == 0 else None
    except (ValueError, OSError):
        return None


def _probe_audio(path, ffprobe, *, stop_event=None):
    cmd = [ffprobe, "-v", "error", "-select_streams", "a:0", "-show_entries",
           "stream=index", "-of", "csv=p=0", str(path)]
    result = run_process(cmd, stop_event=stop_event, timeout_sec=PROBE_TIMEOUT)
    if result.returncode:
        raise ValueError(f"Could not inspect audio streams: {result.stderr.strip()[-800:]}")
    return bool(result.stdout.strip())


def video_has_audio(path: str | os.PathLike[str], ffprobe: str | None = None) -> bool:
    try:
        return _probe_audio(path, ffprobe or find_ffprobe())
    except (ValueError, OSError):
        return False


@dataclass
class AddAudioResult:
    ok: bool
    output_path: str = ""
    error: str = ""
    command: list[str] | None = None


def _write_audio_result(command, destination, *, source, ffprobe, duration,
                        has_audio, overwrite, stop_event, protected_file=None):
    destination = Path(destination)
    if not overwrite:
        destination = Path(avoid_overwrite(destination))
    for protected in (source, protected_file):
        if protected and (destination.resolve() == Path(protected).resolve()
                          or (destination.exists() and os.path.samefile(destination, protected))):
            raise ValueError("Output cannot overwrite an original media file.")

    with OutputTransaction(destination, overwrite=overwrite, unique=not overwrite) as transaction:
        arguments = [*command, str(transaction.stage)]
        result = run_process(arguments, stop_event=stop_event)
        if result.returncode != 0:
            return AddAudioResult(False, error=(result.stderr.strip() or "FFmpeg could not update audio")[-2500:],
                                  command=arguments)
        validate_movie(transaction.stage, ffprobe=ffprobe, stop_event=stop_event,
                       expected_duration=duration, expected_audio=has_audio)
        movie = transaction.commit(stop_event=stop_event)
    return AddAudioResult(True, output_path=movie, command=arguments)


def add_audio_to_video(
    *,
    video_path: str,
    audio_path: str,
    output_path: str | None = None,
    output_dir: str | None = None,
    mode: str = "replace",
    fade_sec: float = 2.0,
    overwrite: bool = False,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    stop_event=None,
) -> AddAudioResult:
    """Add or mix a soundtrack while retaining the complete original video."""
    video_path = str(video_path or "").strip()
    audio_path = str(audio_path or "").strip()
    if not is_video_file(video_path):
        return AddAudioResult(False, error=f"Video not found or unsupported: {video_path}")
    if not is_audio_file(audio_path):
        return AddAudioResult(False, error=f"Audio not found or unsupported: {audio_path}")

    ffmpeg = ffmpeg or find_ffmpeg()
    ffprobe = ffprobe or find_ffprobe()
    try:
        destination = output_path or default_output_path(video_path, output_dir)
        duration, _ = probe_video(video_path, ffprobe=ffprobe, stop_event=stop_event)
        fade = min(duration, max(0.0, float(fade_sec or 0.0)))
        fade_filter = f"afade=t=out:st={duration-fade:.6f}:d={fade:.6f}" if fade else ""
        mix = mode.strip().lower() == "mix" and _probe_audio(video_path, ffprobe, stop_event=stop_event)
        command = [ffmpeg, "-nostdin", "-v", "error", "-progress", "pipe:1", "-y", "-i", video_path,
                   "-stream_loop", "-1", "-i", audio_path, "-map", "0:v:0"]
        if mix:
            filters = ",".join(filter(None, ("volume=0.65", fade_filter)))
            mix_graph = f"[1:a]{filters}[music];[0:a][music]amix=inputs=2:duration=longest:dropout_transition=2[a]"
            command += ["-filter_complex", mix_graph, "-map", "[a]"]
        else:
            command += ["-map", "1:a:0"]
            if fade_filter:
                command += ["-af", fade_filter]
        command += ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-t", f"{duration:.6f}", "-movflags", "+faststart"]
        return _write_audio_result(command, destination, source=video_path, ffprobe=ffprobe,
                                   duration=duration, has_audio=True, overwrite=overwrite,
                                   stop_event=stop_event, protected_file=audio_path)
    except ProcessStopped:
        raise
    except (OSError, ValueError) as exc:
        return AddAudioResult(False, error=str(exc))


def remove_audio_from_video(
    *,
    video_path: str,
    output_path: str | None = None,
    output_dir: str | None = None,
    overwrite: bool = False,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    stop_event=None,
) -> AddAudioResult:
    """Make a validated silent MP4 without overwriting the original."""
    if not is_video_file(video_path):
        return AddAudioResult(False, error=f"Video not found or unsupported: {video_path}")
    ffmpeg = ffmpeg or find_ffmpeg()
    ffprobe = ffprobe or find_ffprobe()
    video = Path(video_path).resolve()
    destination = output_path or Path(output_dir or video.parent) / f"{video.stem}_no_audio.mp4"
    try:
        if not _probe_audio(video, ffprobe, stop_event=stop_event):
            return AddAudioResult(False, error="Selected movie has no audio stream to remove.")
        duration, _ = probe_video(video, ffprobe=ffprobe, stop_event=stop_event)
        command = [ffmpeg, "-nostdin", "-v", "error", "-progress", "pipe:1", "-y", "-i", str(video),
                   "-map", "0:v:0", "-c:v", "copy", "-an", "-movflags", "+faststart"]
        return _write_audio_result(command, destination, source=video, ffprobe=ffprobe,
                                   duration=duration, has_audio=False, overwrite=overwrite,
                                   stop_event=stop_event)
    except ProcessStopped:
        raise
    except (OSError, ValueError) as exc:
        return AddAudioResult(False, error=str(exc))
