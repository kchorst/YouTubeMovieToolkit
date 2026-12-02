import os
import sys
import math
import argparse
import json
import subprocess
from pathlib import Path
from itertools import chain
from uuid import uuid4
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import threading


import make_show as ms
from cot_core.last_run_utils import write_json_atomic
from cot_core.image_support import ensure_decoder, IMAGE_EXTENSIONS
from cot_core.special_media import final_image, reserved_role

from cot_core.movie_artifact import OutputTransaction, validate_movie
from cot_core.process_utils import MediaProcess, ProcessStopped, ProcessTimedOut, run_process
from cot_core.media_selections import media_files, normalize_exclusion, read_exclusions, report_skipped_media
from cot_core.media_timestamps import VideoProbeError, media_timestamp, probe_video
from cot_core.video_audio_core import find_ffprobe, _probe_audio
from cot_flipbook_clips import DEFAULT_FLIPBOOK_SECONDS, DEFAULT_FLIPBOOK_FPS, indexed_flipbooks, _iter_video_files


COT_DIR_NAME = ".cot"
EXCLUDE_DIR_NAME = "Exclude"


StopRequested = ProcessStopped


def _run_ffmpeg_checked(
    cmd: List[str],
    *,
    stop_event: Optional[threading.Event] = None,
    pause_event: Optional[threading.Event] = None,
) -> subprocess.CompletedProcess:
    if cmd and cmd[0] == ms.FFMPEG:
        cmd = [cmd[0], "-nostdin", "-progress", "pipe:1", *cmd[1:]]
    return run_process(cmd, stop_event=stop_event, pause_event=pause_event, **ms._NO_WINDOW_FLAGS)


@dataclass
class TimelineItem:
    kind: str  # 'image' | 'flipbook'
    abs_path: str
    rel_path: str
    ts: float
    ts_source: str
    duration_sec: float
    note: str = ""
    source_rel: str = ""


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _safe_relpath(path: str, root: str) -> str:
    try:
        return os.path.relpath(path, root)
    except Exception:
        return path


def _find_ffprobe() -> str:
    return find_ffprobe()


def _probe_duration_sec(ffprobe: str, path: str) -> Optional[float]:
    """Compatibility helper for callers that expect a missing duration as None."""
    from cot_core.video_audio_core import probe_duration_sec
    return probe_duration_sec(path, ffprobe=ffprobe)


def _load_flipbooks(project_root: str):
    return [(cached, _safe_relpath(source, project_root), float(row["seconds"]))
            for cached, source, row in indexed_flipbooks(project_root)]


def _source_video_items(project_root: str, *, stop_event=None, skipped_media=None):
    ffprobe = _find_ffprobe()
    exclusions = read_exclusions(project_root)
    timeline = []
    for path in _iter_video_files(project_root):
        relative = _safe_relpath(path, project_root)
        if normalize_exclusion(relative) in exclusions:
            continue
        try:
            duration, creation_time = probe_video(path, ffprobe=ffprobe, stop_event=stop_event)
            stamp, origin = media_timestamp(path, creation_time=creation_time)
        except (VideoProbeError, ProcessTimedOut, FileNotFoundError, PermissionError) as exc:
            if skipped_media is None:
                raise
            report_skipped_media(skipped_media, relative, str(exc))
            continue
        timeline.append(TimelineItem("video", path, relative, stamp, origin, duration))
    return timeline


def _build_timeline(
    *, project_root: str, flipbook_window_min: int, prefer_window_min: int,
    flipbook_target_sec: float, out_fps: int, include_flipbooks=True,
    dry_run=False, stop_event=None, skipped_media=None,
) -> List[TimelineItem]:
    exclusions = read_exclusions(project_root)
    timeline = []
    for relative in media_files(project_root):
        if stop_event is not None and stop_event.is_set():
            raise StopRequested()
        if normalize_exclusion(relative) in exclusions or Path(relative).suffix.casefold() not in IMAGE_EXTENSIONS:
            continue
        path = os.path.join(project_root, relative)
        if reserved_role(path):
            continue
        ensure_decoder(path)
        try:
            stamp, source = media_timestamp(path, image=True)
        except OSError as exc:
            if skipped_media is None:
                raise
            report_skipped_media(skipped_media, relative, str(exc))
            continue
        timeline.append(TimelineItem("image", path, relative, stamp, source, 0.0))

    if not include_flipbooks:
        timeline.extend(_source_video_items(project_root, stop_event=stop_event, skipped_media=skipped_media))
    else:
        ffprobe = _find_ffprobe()
        indexed = set()
        for cached, original, row in indexed_flipbooks(project_root, stop_event=stop_event,
                                                       skipped_media=skipped_media):
            relative = _safe_relpath(original, project_root)
            try:
                duration, creation_time = probe_video(original, ffprobe=ffprobe, stop_event=stop_event)
                stamp, source = media_timestamp(original, creation_time=creation_time)
            except (VideoProbeError, ProcessTimedOut, FileNotFoundError, PermissionError) as exc:
                if skipped_media is None:
                    raise
                report_skipped_media(skipped_media, relative, str(exc))
                continue
            actual = float(row["seconds"])
            if abs(actual - min(duration, flipbook_target_sec)) > 2 / float(out_fps):
                continue
            timeline.append(TimelineItem("flipbook", cached, _safe_relpath(cached, project_root),
                                         stamp, source, actual, source_rel=relative))
            indexed.add(normalize_exclusion(relative))
        covered = exclusions | indexed | {normalize_exclusion(path) for path in (skipped_media or {})}
        missing = sorted(rel for path in _iter_video_files(project_root)
                         if normalize_exclusion(rel := _safe_relpath(path, project_root)) not in covered)
        if skipped_media is not None:
            for relative in missing:
                report_skipped_media(skipped_media, relative, "Flipbook is missing, stale or uses different timing.")
        elif missing:
            detail = ", ".join(missing[:6])
            if len(missing) > 6:
                detail += f" (+{len(missing) - 6} more)"
            message = f"Flipbooks missing, stale or using a different timing policy: {detail}"
            if not dry_run:
                raise ValueError(message + ". Prepare selected clips before compiling the movie.")
            print("  " + message, flush=True)
    return sorted(timeline, key=lambda item: (item.ts, normalize_exclusion(item.source_rel or item.rel_path),
                                              item.source_rel or item.rel_path))


def _write_last_run(project_root: str, items: List[TimelineItem], settings: Dict) -> str:
    run_id = uuid4().hex
    out_path = Path(project_root) / COT_DIR_NAME / "show_runs" / f"{run_id}.json"
    payload = {
        "run_id": run_id,
        "source": os.path.abspath(project_root),
        "status": "running",
        "updated_at": _now_iso(),
        "settings": settings,
        "items": [
            {"kind": item.kind, "rel_path": item.rel_path, "ts": item.ts,
             "ts_source": item.ts_source, "duration_sec": item.duration_sec, "note": item.note,
             "source_rel": item.source_rel}
            for item in items
        ],
    }
    write_json_atomic(str(out_path), payload)
    return str(out_path)


def _finish_last_run(last_run_path, *, status, output_path=None, integrity=None, error=None, skipped_media=None):
    report = Path(last_run_path)
    payload = json.loads(report.read_text(encoding="utf-8"))
    payload["status"] = status
    payload["updated_at"] = _now_iso()
    if output_path is not None:
        payload["output"] = {"path": output_path, "integrity": {"ok": True, **integrity}}
    if error is not None:
        payload["error"] = str(error)
    if skipped_media:
        payload["skipped_media"] = skipped_media
    write_json_atomic(str(report), payload)
    if status in {"success", "preview"}:
        write_json_atomic(str(report.parent.parent / "show_last_run.json"), payload)


def _parse_num_ranges(text: str) -> List[int]:
    nums: List[int] = []
    for tok in text.replace(",", " ").split():
        tok = tok.strip()
        if not tok:
            continue
        if "-" in tok:
            a, b = tok.split("-", 1)
            if a.strip().isdigit() and b.strip().isdigit():
                start = int(a)
                end = int(b)
                if start > end:
                    start, end = end, start
                nums.extend(list(range(start, end + 1)))
            continue
        if tok.isdigit():
            nums.append(int(tok))

    seen = set()
    out: List[int] = []
    for n in nums:
        if n in seen:
            continue
        seen.add(n)
        out.append(n)
    return out


def _append_excludes_from_last_run(project_root: str, sel: str) -> None:
    last = os.path.join(project_root, COT_DIR_NAME, "show_last_run.json")
    if not os.path.isfile(last):
        print("\n  ERROR: No last-run file found. Run the mixed show once first.")
        raise SystemExit(2)

    with open(last, "r", encoding="utf-8") as f:
        st = json.load(f) or {}

    items = st.get("items") if isinstance(st, dict) else None
    if not isinstance(items, list) or not items:
        print("\n  ERROR: Last-run file has no items.")
        raise SystemExit(2)

    nums = _parse_num_ranges(sel)
    if not nums:
        print("\n  ERROR: No valid indices.")
        raise SystemExit(2)

    from cot_core.media_selections import add_exclusions, manifest_path, normalize_exclusion, read_exclusions

    existing = read_exclusions(project_root)
    additions = set()
    for index in nums:
        if 1 <= index <= len(items):
            item = items[index - 1]
            if path := item.get("source_rel") or item.get("rel_path"):
                if normalize_exclusion(path) not in existing:
                    additions.add(path)
    if additions:
        add_exclusions(project_root, additions)
    print(f"\n  Added {len(additions)} exclude(s). File: {manifest_path(project_root)}")


def _open_from_last_run(project_root: str, sel: str) -> None:
    last = os.path.join(project_root, COT_DIR_NAME, "show_last_run.json")
    if not os.path.isfile(last):
        print("\n  ERROR: No last-run file found. Run the mixed show once first.")
        raise SystemExit(2)

    with open(last, "r", encoding="utf-8") as f:
        st = json.load(f) or {}

    items = st.get("items") if isinstance(st, dict) else None
    if not isinstance(items, list) or not items:
        print("\n  ERROR: Last-run file has no items.")
        raise SystemExit(2)

    nums = _parse_num_ranges(sel)
    if not nums:
        print("\n  ERROR: No valid indices.")
        raise SystemExit(2)

    for n in nums:
        if not (1 <= n <= len(items)):
            continue
        rel = str(items[n - 1].get("rel_path") or "").strip()
        if not rel:
            continue
        abs_path = os.path.join(project_root, rel)
        try:
            os.startfile(abs_path)  # type: ignore[attr-defined]
        except Exception as e:
            print(f"  Could not open {rel}: {e}")


def _build_image_segment(
    *,
    images: List[str],
    out_path: str,
    frames_per_image: int,
    fps: int,
    final_hold_frames: int,
    final_fade_frames: int,
    is_final_segment: bool,
    project_root: str,
    skipped_media=None,
    stop_event: Optional[threading.Event] = None,
    pause_event: Optional[threading.Event] = None,
) -> Tuple[bool, float, float, int]:
    planned_frames = len(images) * frames_per_image
    if is_final_segment:
        planned_frames += final_hold_frames + final_fade_frames
    duration = planned_frames / fps
    frames_written = 0
    final_start_sec = 0.0
    image_count = 0
    process = None

    def read_frames():
        for index, path in enumerate(images):
            if process is not None:
                process.check(wait_for_resume=True)
            elif stop_event is not None and stop_event.is_set():
                raise ProcessStopped()
            if index % 25 == 0 or index == len(images) - 1:
                print(f"    [{index + 1}/{len(images)}] images", flush=True)
            frame = ms.prepare_frame(path)
            if frame is not None:
                yield frame
            elif skipped_media is None:
                raise RuntimeError(f"Cannot decode selected still image: {path}; movie not completed")
            else:
                report_skipped_media(skipped_media, _safe_relpath(path, project_root),
                                     "Could not decode the still image. See the preceding image error.")

    def write_image(frame, *, closing=False):
        nonlocal frames_written, final_start_sec, image_count
        hold_frames = frames_per_image
        if closing:
            final_start_sec = frames_written / fps
            hold_frames += final_hold_frames
        raw = frame.tobytes()
        for _ in range(hold_frames):
            process.write(raw)
            frames_written += 1
        if closing:
            for faded_bytes in ms.make_fade_frames(frame, final_fade_frames):
                process.write(faded_bytes)
                frames_written += 1
        image_count += 1

    cmd = [
        ms.FFMPEG,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostats",
        "-y",
        "-f",
        "rawvideo",
        "-vcodec",
        "rawvideo",
        "-s",
        f"{ms.WIDTH}x{ms.HEIGHT}",
        "-pix_fmt",
        "rgb24",
        "-r",
        str(fps),
        "-i",
        "pipe:0",
        "-f",
        "lavfi",
        "-i",
        f"anullsrc=channel_layout=stereo:sample_rate=44100:d={duration:.9f}",
        "-t", f"{duration:.9f}",
        "-c:v",
        "libx264",
        "-preset",
        ms.PRESET,
        "-crf",
        ms.CRF,
        "-pix_fmt",
        ms.PIX_FMT,
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        # All segments must use identical video timescales; mixing the
        # default 1/10240 image stream with 1/90000 flipbooks causes FFmpeg
        # concat to skip frames and stretch the final MP4's timestamps.
        "-video_track_timescale",
        "90000",
        out_path,
    ]
    if skipped_media is not None:
        # Stop the silent audio at the actual video length if any frames were skipped.
        cmd.insert(-1, "-shortest")

    try:
        frames = read_frames()
        first = next(frames, None)
        if first is None:
            return skipped_media is not None, 0.0, 0.0, 0
        with MediaProcess(cmd, stop_event=stop_event, pause_event=pause_event,
                          accepts_input=True, capture_stdout=False, **ms._NO_WINDOW_FLAGS) as process:
            if is_final_segment:
                last = first
                for frame in frames:
                    write_image(last)
                    last = frame
                write_image(last, closing=True)
            else:
                for frame in chain((first,), frames):
                    write_image(frame)
            result = process.finish()
            if result.returncode:
                raise RuntimeError(result.stderr.strip()[-2000:] or f"FFmpeg exited with {result.returncode}")
    except ProcessStopped:
        raise
    except Exception as exc:
        print(f"\n  Segment exception: {exc}")
        if process is not None and process.stderr_tail.strip():
            print(process.stderr_tail.strip()[-2000:])
        return False, 0.0, 0.0, 0
    return True, frames_written / fps, final_start_sec, image_count


def _build_flipbook_segment(
    *,
    src_path: str,
    out_path: str,
    fps: int,
    target_sec: float,
    reject_decode_errors: bool = False,
    stop_event: Optional[threading.Event] = None,
    pause_event: Optional[threading.Event] = None,
) -> bool:
    # Normalize timestamps and streams before concatenation. Source flipbooks
    # may have low/variable frame rates, missing audio, or unusual time bases.
    vf = (
        "setpts=PTS-STARTPTS,"
        f"fps={fps},"
        f"scale={ms.WIDTH}:{ms.HEIGHT}:force_original_aspect_ratio=decrease,"
        f"pad={ms.WIDTH}:{ms.HEIGHT}:(ow-iw)/2:(oh-ih)/2,"
        "format=yuv420p,setpts=N/(" + str(fps) + "*TB)"
    )

    cmd = [
        ms.FFMPEG, "-hide_banner", "-loglevel", "error", "-nostats", "-y",
        *(["-xerror"] if reject_decode_errors else []), "-i", src_path,
        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
        "-map", "0:v:0", "-map", "1:a:0",
        "-vf", vf,
        "-t", f"{target_sec:.6f}",
        "-r", str(fps),
        "-c:v", "libx264", "-preset", ms.PRESET, "-crf", ms.CRF,
        "-pix_fmt", ms.PIX_FMT,
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
        "-video_track_timescale", "90000",
        "-shortest", out_path,
    ]

    r = _run_ffmpeg_checked(cmd, stop_event=stop_event, pause_event=pause_event)
    if r.returncode != 0:
        print("\n  FFmpeg flipbook segment error:")
        print((r.stderr or "")[-2000:])
        return False
    return True


def _build_original_video_segment(
    *, src_path: str, out_path: str, fps: int, target_sec: float,
    reject_decode_errors: bool = False, stop_event: Optional[threading.Event] = None,
    pause_event: Optional[threading.Event] = None,
) -> bool:
    """Convert original video at normal speed, preserving source audio if present."""
    vf = (f"setpts=PTS-STARTPTS,fps={fps},"
          f"scale={ms.WIDTH}:{ms.HEIGHT}:force_original_aspect_ratio=decrease,"
          f"pad={ms.WIDTH}:{ms.HEIGHT}:(ow-iw)/2:(oh-ih)/2,format=yuv420p")
    sound = _probe_audio(src_path, _find_ffprobe(), stop_event=stop_event)
    cmd = [ms.FFMPEG, '-hide_banner', '-loglevel', 'error', '-nostats', '-y',
           *(['-xerror'] if reject_decode_errors else []), '-i', src_path]
    if not sound:
        cmd += ['-f', 'lavfi', '-i', 'anullsrc=channel_layout=stereo:sample_rate=44100']
    cmd += ['-map', '0:v:0', '-map', '0:a:0' if sound else '1:a:0',
            '-vf', vf, '-af', 'apad', '-t', f'{target_sec:.6f}', '-r', str(fps),
            '-c:v', 'libx264', '-preset', ms.PRESET, '-crf', ms.CRF,
            '-pix_fmt', ms.PIX_FMT, '-c:a', 'aac', '-b:a', '128k',
            '-ar', '44100', '-ac', '2', '-video_track_timescale', '90000', out_path]
    result = _run_ffmpeg_checked(cmd, stop_event=stop_event, pause_event=pause_event)
    if result.returncode:
        print(f'  Original video encoding failed: {(result.stderr or "")[-2000:]}', flush=True)
        return False
    return True


def _concat_segments(
    segments: List[str],
    out_path: str,
    *,
    stop_event: Optional[threading.Event] = None,
    pause_event: Optional[threading.Event] = None,
) -> bool:
    list_path = os.path.join(os.path.dirname(out_path), "_concat_list.txt")
    with open(list_path, "w", encoding="utf-8") as f:
        for p in segments:
            # FFmpeg concat quoting requires closing the single-quoted
            # string, escaping the quote, and reopening it. Doubling a quote
            # does not work reliably for paths such as O'Brien's Trip.
            safe = Path(p).resolve().as_posix().replace("'", r"'\''")
            f.write(f"file '{safe}'\n")

    # Mixed source encoders/timebases make concat stream-copy unsafe: it may
    # succeed while yielding skipped frames or compressed playback durations.
    cmd = [
        ms.FFMPEG,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostats",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        list_path,
        "-c:v",
        "libx264",
        "-preset",
        ms.PRESET,
        "-crf",
        ms.CRF,
        "-pix_fmt",
        ms.PIX_FMT,
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        out_path,
    ]

    r2 = _run_ffmpeg_checked(cmd, stop_event=stop_event, pause_event=pause_event)
    if r2.returncode != 0:
        print("\n  FFmpeg concat error:")
        print((r2.stderr or "")[-2000:])
        return False
    try:
        os.remove(list_path)
    except Exception:
        pass
    return True


def _add_audio_duck(
    *,
    video_path: str,
    audio_path: str,
    total_duration: float,
    final_image_start: float,
    audio_fade_sec: float,
    duck_db: float,
    output_path: str,
    stop_event: Optional[threading.Event] = None,
    pause_event: Optional[threading.Event] = None,
) -> bool:
    fade_start = max(0.0, final_image_start - audio_fade_sec)
    duck_gain = math.pow(10.0, duck_db / 20.0)

    fc = (
        f"[0:a]volume={duck_gain:.6f}[fb];"
        f"[1:a]atrim=0:{total_duration:.6f},asetpts=N/SR/TB[m];"
        f"[m][fb]amix=inputs=2:duration=first:dropout_transition=0[mix];"
        f"[mix]afade=t=out:st={fade_start:.3f}:d={audio_fade_sec:.3f}[aout]"
    )

    cmd = [
        ms.FFMPEG,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostats",
        "-y",
        "-i",
        video_path,
        "-stream_loop",
        "-1",
        "-i",
        audio_path,
        "-filter_complex",
        fc,
        "-map",
        "0:v:0",
        "-map",
        "[aout]",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-t",
        f"{total_duration:.6f}",
        "-threads",
        ms.THREADS,
        output_path,
    ]

    r = _run_ffmpeg_checked(cmd, stop_event=stop_event, pause_event=pause_event)
    if r.returncode != 0:
        print("\n  FFmpeg audio mix error:")
        print((r.stderr or "")[-2000:])
        return False

    return True


def run_show(
    *,
    project_root: str,
    bpm: int,
    frames_per_image: int,
    final_hold_frames: int,
    final_fade_frames: int,
    audio_fade_sec: float,
    flipbook_window_min: int,
    prefer_window_min: int,
    flipbook_sec: float,
    output_fps: int,
    duck_db: float,
    audio_path: Optional[str],
    dry_run: bool,
    include_flipbooks: bool = True,
    output_dir: Optional[str] = None,
    stop_event: Optional[threading.Event] = None,
    pause_event: Optional[threading.Event] = None,
    skipped_media=None,
) -> Optional[str]:
    settings = {
        "bpm": bpm,
        "output_fps": output_fps,
        "frames_per_image": frames_per_image,
        "flipbook_window_min": flipbook_window_min,
        "prefer_window_min": prefer_window_min,
        "flipbook_sec": flipbook_sec,
        "duck_db": duck_db,
        "dry_run": dry_run,
    }

    timeline = _build_timeline(
        project_root=project_root,
        flipbook_window_min=flipbook_window_min,
        prefer_window_min=prefer_window_min,
        flipbook_target_sec=flipbook_sec,
        out_fps=output_fps,
        include_flipbooks=include_flipbooks,
        dry_run=dry_run,
        stop_event=stop_event,
        skipped_media=skipped_media,
    )

    # Designated ending image overrides capture timestamps and follows every clip.
    # The ordinary image collector excludes all reserved final.* and thumbnail.*
    # assets so that an ending is not repeated and thumbnails are not spliced in.
    selected_final = final_image(project_root, exclusions=read_exclusions(project_root))
    if selected_final:
        ensure_decoder(selected_final)
        timeline = [it for it in timeline if os.path.normcase(os.path.normpath(it.abs_path))
                    != os.path.normcase(os.path.normpath(selected_final))]
        try:
            stamp, stamp_source = media_timestamp(selected_final, image=True)
        except OSError as exc:
            if skipped_media is None:
                raise
            report_skipped_media(skipped_media, _safe_relpath(selected_final, project_root), str(exc))
        else:
            timeline.append(TimelineItem(kind="image", abs_path=selected_final,
                rel_path=_safe_relpath(selected_final, project_root), ts=stamp,
                ts_source=stamp_source, duration_sec=0, note="designated closing image"))
            print(f"  Designated closing image: {os.path.basename(selected_final)} (last, hold + fade)", flush=True)

    try:
        last_run_path = _write_last_run(project_root, timeline, settings)
    except OSError as exc:
        raise OSError(f"Could not create the .cot work folder in {project_root}: {exc}. "
                      "Check the folder permissions or use a writable working copy of the trip.") from exc

    print("\n  Mixed Media Show")
    print(f"  Project: {project_root}")
    print(f"  Timeline items: {len(timeline)}")
    print(f"  Last-run report: {last_run_path}")

    img_ct = sum(1 for it in timeline if it.kind == "image")
    fb_ct = sum(1 for it in timeline if it.kind == "flipbook")
    video_ct = sum(1 for it in timeline if it.kind == "video")
    print(f"  Images: {img_ct}")
    print(f"  Flipbooks: {fb_ct}")
    print(f"  Original videos: {video_ct}")
    print(f"  Media order: chronological capture timestamps (filename, then EXIF or video metadata, then file date)", flush=True)
    if img_ct == 0:
        print("  WARNING: No still photos were found in the selected SOURCE folder.", flush=True)
        print("  Check that the exact trip folder (not a parent/holding folder) was selected.", flush=True)
    else:
        print(f"  {img_ct} still photos included in the movie timeline.", flush=True)
    if (img_ct + fb_ct + video_ct) != len(timeline):
        raise RuntimeError("Internal timeline count mismatch; refusing incomplete output")

    if dry_run:
        _finish_last_run(last_run_path, status="preview")
        print("\n  DRY RUN — no movie will be rendered.")
        print("\n  Items:")
        for i, it in enumerate(timeline[:120], 1):
            stamp = datetime.fromtimestamp(it.ts).strftime("%Y-%m-%d %H:%M:%S") if it.ts else "?"
            print(f"  {i:>4}. {it.kind[:3].upper()}  {stamp}  {it.rel_path}")
        if len(timeline) > 120:
            print(f"\n  ... showing first 120 of {len(timeline)}")
        return

    folder_name = os.path.basename(os.path.normpath(project_root))
    destination = os.path.abspath(output_dir) if output_dir else os.path.abspath(project_root)
    out_base = os.path.join(destination, folder_name + "_mixed.mp4")
    print(f"  Output folder: {destination}", flush=True)

    try:
        if not timeline:
            raise ValueError("No usable media remained in the selected project. No MP4 was created.")
        with OutputTransaction(out_base, unique=True) as output:
            return _render_timeline(
                output=output, timeline=timeline, img_ct=img_ct, output_fps=output_fps,
                frames_per_image=frames_per_image, final_hold_frames=final_hold_frames,
                final_fade_frames=final_fade_frames, audio_path=audio_path,
                audio_fade_sec=audio_fade_sec, duck_db=duck_db, flipbook_sec=flipbook_sec,
                last_run_path=last_run_path, stop_event=stop_event, pause_event=pause_event,
                project_root=project_root, skipped_media=skipped_media,
            )
    except Exception as exc:
        try:
            _finish_last_run(last_run_path, status="cancelled" if isinstance(exc, ProcessStopped)
                             else "failed", error=exc, skipped_media=skipped_media)
        except OSError as report_error:
            exc.add_note(f"Could not write the job report: {report_error}")
        raise


def _render_timeline(*, output, timeline, img_ct, output_fps, frames_per_image,
                     final_hold_frames, final_fade_frames, audio_path, audio_fade_sec,
                     duck_db, flipbook_sec, last_run_path, stop_event, pause_event,
                     project_root, skipped_media):
    temp_root = str(output.stage.parent)
    segments: List[str] = []
    pending_images: List[str] = []

    total_duration = 0.0
    final_image_start_global = 0.0
    encoded_image_count = 0

    def _flush_images(is_final: bool) -> None:
        nonlocal total_duration, final_image_start_global, encoded_image_count
        if not pending_images:
            return

        if stop_event is not None and stop_event.is_set():
            raise StopRequested()

        print(f"\n  Encoding images: {len(pending_images)}", flush=True)

        seg_path = os.path.join(temp_root, f"seg_img_{len(segments)+1:04d}.mp4")
        ok, dur, final_start, image_count = _build_image_segment(
            images=list(pending_images),
            out_path=seg_path,
            frames_per_image=frames_per_image,
            fps=output_fps,
            final_hold_frames=final_hold_frames,
            final_fade_frames=final_fade_frames,
            is_final_segment=is_final,
            project_root=project_root,
            skipped_media=skipped_media,
            stop_event=stop_event,
            pause_event=pause_event,
        )
        if not ok:
            raise RuntimeError("failed to build image segment")

        pending_images.clear()
        if not image_count:
            return
        segments.append(seg_path)
        encoded_image_count += image_count
        if is_final:
            final_image_start_global = total_duration + final_start
        total_duration += dur

    ffprobe = _find_ffprobe()
    for it in timeline:
        if stop_event is not None and stop_event.is_set():
            raise StopRequested()
        if pause_event is not None:
            while pause_event.is_set():
                if stop_event is not None and stop_event.is_set():
                    raise StopRequested()
                time.sleep(0.15)

        if it.kind == "image":
            pending_images.append(it.abs_path)
            continue

        _flush_images(is_final=False)

        if stop_event is not None and stop_event.is_set():
            raise StopRequested()

        print(f"\n  Encoding {'original video' if it.kind == 'video' else 'flipbook'}: {it.rel_path}", flush=True)
        seg_path = os.path.join(temp_root, f"seg_vid_{len(segments)+1:04d}.mp4")
        fb_sec = float(it.duration_sec) if float(it.duration_sec) > 0.0 else float(flipbook_sec)
        segment_builder = _build_original_video_segment if it.kind == 'video' else _build_flipbook_segment
        try:
            ok = segment_builder(
                src_path=it.abs_path,
                out_path=seg_path,
                fps=output_fps,
                target_sec=fb_sec,
                reject_decode_errors=skipped_media is not None,
                stop_event=stop_event,
                pause_event=pause_event,
            )
            if not ok:
                raise VideoProbeError(f"Could not encode the {it.kind}. See the preceding FFmpeg error.")
            if skipped_media is not None:
                validate_movie(seg_path, ffprobe=ffprobe, stop_event=stop_event, expected_audio=True,
                               expected_duration=fb_sec, duration_tolerance=max(0.15, 2 / output_fps))
        except (ValueError, ProcessTimedOut) as exc:
            if skipped_media is None:
                raise
            report_skipped_media(skipped_media, it.source_rel or it.rel_path, str(exc))
            continue
        segments.append(seg_path)
        total_duration += fb_sec

    _flush_images(is_final=True)
    skipped_images = sum(1 for it in timeline if it.kind == "image" and it.rel_path in (skipped_media or {}))
    if encoded_image_count + skipped_images != img_ct:
        raise RuntimeError(
            f"Missing still photos: timeline selected {img_ct}, but only "
            f"{encoded_image_count} were encoded; refusing incomplete movie."
        )
    print(f"  Verified still photo segments: {encoded_image_count}/{img_ct}", flush=True)
    if not segments:
        raise RuntimeError("No usable media remained in the selected project. No MP4 was created.")

    concat_out = os.path.join(temp_root, "_concat.mp4") if audio_path else str(output.stage)
    print(f"\n  Concatenating {len(segments)} segments...", flush=True)
    if stop_event is not None and stop_event.is_set():
        raise StopRequested()
    if not _concat_segments(segments, concat_out, stop_event=stop_event, pause_event=pause_event):
        raise RuntimeError("failed to concat segments")

    tolerance = 0.15 + len(segments) * max(0.04, 1 / float(output_fps))
    integrity = validate_movie(concat_out, ffprobe=ffprobe, stop_event=stop_event,
                               expected_duration=total_duration, duration_tolerance=tolerance)
    if audio_path:
        if not _add_audio_duck(
            video_path=concat_out, audio_path=audio_path, total_duration=integrity["duration_sec"],
            final_image_start=final_image_start_global, audio_fade_sec=audio_fade_sec,
            duck_db=duck_db, output_path=str(output.stage),
            stop_event=stop_event, pause_event=pause_event,
        ):
            raise RuntimeError("Failed to add selected audio.")
        integrity = validate_movie(output.stage, ffprobe=ffprobe, stop_event=stop_event,
                                   expected_duration=integrity["duration_sec"], expected_audio=True)

    movie = output.commit(stop_event=stop_event)
    print(f"\n  Saved: {movie}")
    try:
        _finish_last_run(last_run_path, status="success", output_path=movie, integrity=integrity,
                         skipped_media=skipped_media)
    except OSError as exc:
        # The completed movie is already safely published. Preserve the exact
        # return value and surface the independent reporting failure.
        print(f"  Could not update the movie job report {last_run_path}: {exc}", flush=True)
    return movie


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True, help="Absolute path to a project folder")
    parser.add_argument("--bpm", type=int, default=120)
    parser.add_argument("--flipbook-window-min", type=int, default=10)
    parser.add_argument("--prefer-window-min", type=int, default=2)
    parser.add_argument("--flipbook-sec", type=float, default=DEFAULT_FLIPBOOK_SECONDS)
    parser.add_argument("--output-fps", type=int, default=30)
    parser.add_argument("--duck-db", type=float, default=-18.0)
    parser.add_argument("--audio", default=None, help="Audio track path (mp3/wav)")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-flipbooks", action="store_true", help="Render original videos at normal speed (do not use flipbooks)")

    parser.add_argument("--exclude", default=None, help="Append exclude(s) by last-run indices/ranges (e.g. 3 or 10-20)")
    parser.add_argument("--open", default=None, help="Open item(s) by last-run indices/ranges")

    args = parser.parse_args()

    project_root = os.path.abspath(args.project)
    if not os.path.isdir(project_root):
        print(f"\n  ERROR: Project not found: {project_root}")
        raise SystemExit(1)

    if args.exclude:
        _append_excludes_from_last_run(project_root, str(args.exclude))
        return

    if args.open:
        _open_from_last_run(project_root, str(args.open))
        return

    bpm = int(args.bpm)
    sec_per_image = 60.0 / bpm
    frames_per_image = round(sec_per_image * int(args.output_fps))
    audio_fade_sec = 4 * sec_per_image

    # Use make_show's final settings defaults
    final_hold_frames = round(2.0 * int(args.output_fps))
    final_fade_frames = round(2.0 * int(args.output_fps))

    run_show(
        project_root=project_root,
        bpm=bpm,
        frames_per_image=frames_per_image,
        final_hold_frames=final_hold_frames,
        final_fade_frames=final_fade_frames,
        audio_fade_sec=audio_fade_sec,
        flipbook_window_min=int(args.flipbook_window_min),
        prefer_window_min=int(args.prefer_window_min),
        flipbook_sec=float(args.flipbook_sec),
        output_fps=int(args.output_fps),
        duck_db=float(args.duck_db),
        audio_path=str(args.audio) if args.audio else None,
        dry_run=bool(args.dry_run),
        include_flipbooks=(not bool(args.no_flipbooks)),
    )


if __name__ == "__main__":
    main()
