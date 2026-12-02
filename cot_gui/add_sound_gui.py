"""
cot_gui/add_sound_gui.py
GUI workflow: add music/audio to existing movie files without modifying originals.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from dataclasses import dataclass, field

SCRIPTS_DIR = os.environ.get(
    "COT_SCRIPTS_DIR",
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
sys.path.insert(0, SCRIPTS_DIR)

from cot_core.process_utils import ProcessStopped

import customtkinter as ctk
from tkinter import filedialog, messagebox

from cot_gui.cot_base_gui import CotBaseWindow
from cot_core.crash_utils import install_global_crash_handler
from cot_core.video_audio_core import (
    AUDIO_EXTS,
    VIDEO_EXTS,
    add_audio_to_video,
    remove_audio_from_video,
    default_output_path,
    detect_audio_for_video,
    list_video_files,
)

try:
    import cot_config as cfg
    cfg.load(gui_mode=True)
    HAS_CONFIG = True
except Exception:
    cfg = None
    HAS_CONFIG = False


def _cfg_get(key: str, default: str = "") -> str:
    if not HAS_CONFIG:
        return default
    try:
        return str(cfg.get(key, default) or default)
    except Exception:
        return default


def _cfg_set(**updates) -> None:
    if not HAS_CONFIG:
        return
    try:
        for key, value in updates.items():
            cfg.set(key, value, save_now=False)
        cfg.save()
    except Exception:
        pass


@dataclass
class AudioRunSummary:
    """Structured result to keep UI status and the completion dialog consistent."""
    total: int = 0
    done: int = 0
    skipped: int = 0
    failed: int = 0
    stopped: bool = False
    outputs: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def describe_completion(summary: AudioRunSummary) -> tuple[str, str]:
    """Return a result-specific status and a readable final message."""
    if summary.stopped:
        label = "Stopped"
    elif summary.failed or summary.skipped:
        label = "Finished with issues" if summary.done else "No new movies created"
    else:
        label = "Completed" if summary.done else "No new movies created"
    message = (f"{label}\n\n"
               f"New movies created: {summary.done}\n"
               f"Skipped: {summary.skipped}\n"
               f"Failed: {summary.failed}")
    if summary.outputs:
        message += "\n\nSaved to:\n" + summary.outputs[-1]
        if len(summary.outputs) > 1:
            message += f"\n(and {len(summary.outputs) - 1} other new movies; see log)"
        message += "\n\nUse 'Play New Movie' to review the result."
    if summary.errors:
        message += "\n\nFirst error: " + summary.errors[0][:300]
    return label, message


def open_in_default_player(movie_path: str) -> None:
    """Open a real movie only; let the GUI report missing players/files."""
    if not movie_path or not os.path.isfile(movie_path):
        raise FileNotFoundError("The movie file does not exist. Choose a valid MP4 first.")
    if sys.platform == "win32":
        os.startfile(movie_path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", movie_path])
    else:
        subprocess.Popen(["xdg-open", movie_path])


class AddSoundGui(CotBaseWindow):
    def __init__(self):
        super().__init__(
            title="Add / Replace / Remove Movie Audio",
            subtitle="Update a movie's sound without modifying the original MP4",
            width=960,
            height=685, scroll_options=True,
        )
        self._stop_event = threading.Event()
        self._running = False
        self._last_output_movie = ""
        self._batch_outputs = []
        self._build_options()
        self._build_action_buttons()
        self._apply_mode_from_env()

    def _build_options(self) -> None:
        self.options_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            self.options_frame,
            text="Workflow",
            font=ctk.CTkFont(size=12, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, columnspan=4, sticky="w", padx=12, pady=(10, 6))

        self._mode_var = ctk.StringVar(value="Single movie")
        ctk.CTkLabel(self.options_frame, text="Mode:", anchor="w").grid(row=1, column=0, sticky="w", padx=12, pady=6)
        ctk.CTkOptionMenu(
            self.options_frame,
            values=["Single movie", "Batch folder"],
            variable=self._mode_var,
            command=lambda _v: self._on_mode_change(),
            width=160,
        ).grid(row=1, column=1, sticky="w", padx=8, pady=6)

        self._target_label = ctk.CTkLabel(self.options_frame, text="Movie file:", anchor="w")
        self._target_label.grid(row=2, column=0, sticky="w", padx=12, pady=6)
        self._target_var = ctk.StringVar(value=_cfg_get("LAST_VIDEO_PATH", ""))
        self._target_var.trace_add("write", lambda *_: self._on_target_changed())
        ctk.CTkEntry(self.options_frame, textvariable=self._target_var, width=420).grid(
            row=2, column=1, columnspan=2, sticky="ew", padx=8, pady=6
        )
        ctk.CTkButton(self.options_frame, text="Browse", width=85, command=self._browse_target).grid(row=2, column=3, padx=8, pady=6)

        ctk.CTkLabel(self.options_frame, text="Audio source (not needed to remove audio):", anchor="w").grid(row=3, column=0, sticky="w", padx=12, pady=6)
        self._audio_mode_var = ctk.StringVar(value="Auto-detect matching/same-folder audio")
        ctk.CTkOptionMenu(
            self.options_frame,
            values=["Auto-detect matching/same-folder audio", "Use selected audio for all"],
            variable=self._audio_mode_var,
            command=lambda _v: self._on_audio_mode_change(),
            width=300,
        ).grid(row=3, column=1, columnspan=2, sticky="w", padx=8, pady=6)

        ctk.CTkLabel(self.options_frame, text="Selected audio:", anchor="w").grid(row=4, column=0, sticky="w", padx=12, pady=6)
        self._audio_var = ctk.StringVar(value=_cfg_get("LAST_AUDIO_PATH", ""))
        self._audio_entry = ctk.CTkEntry(self.options_frame, textvariable=self._audio_var, width=420)
        self._audio_entry.grid(row=4, column=1, columnspan=2, sticky="ew", padx=8, pady=6)
        self._audio_browse = ctk.CTkButton(self.options_frame, text="Browse", width=85, command=self._browse_audio)
        self._audio_browse.grid(row=4, column=3, padx=8, pady=6)

        ctk.CTkLabel(self.options_frame, text="Output folder:", anchor="w").grid(row=5, column=0, sticky="w", padx=12, pady=6)
        self._output_var = ctk.StringVar(value=_cfg_get("OUTPUT_DIR", ""))
        ctk.CTkEntry(self.options_frame, textvariable=self._output_var, width=420).grid(
            row=5, column=1, columnspan=2, sticky="ew", padx=8, pady=6
        )
        ctk.CTkButton(self.options_frame, text="Browse", width=85, command=self._browse_output).grid(row=5, column=3, padx=8, pady=6)

        ctk.CTkLabel(self.options_frame, text="Audio action:", anchor="w").grid(row=6, column=0, sticky="w", padx=12, pady=6)
        self._mix_mode_var = ctk.StringVar(value="Replace/add selected audio")
        ctk.CTkOptionMenu(
            self.options_frame,
            values=["Replace/add selected audio", "Mix with existing movie audio", "Remove all audio"],
            command=lambda _v: self._on_audio_mode_change(),
            variable=self._mix_mode_var,
            width=240,
        ).grid(row=6, column=1, sticky="w", padx=8, pady=6)

        ctk.CTkLabel(self.options_frame, text="Fade out seconds:", anchor="w").grid(row=6, column=2, sticky="e", padx=8, pady=6)
        self._fade_var = ctk.StringVar(value=str(_cfg_get("MAKE_SHOW_AUDIO_FADE_SEC", "2.0")))
        ctk.CTkEntry(self.options_frame, textvariable=self._fade_var, width=80).grid(row=6, column=3, sticky="w", padx=8, pady=6)

        self._hint = ctk.CTkLabel(
            self.options_frame,
            text="Non-destructive: outputs are saved as *_with_audio.mp4. Originals are not modified.",
            text_color="gray",
            font=ctk.CTkFont(size=10),
            anchor="w",
        )
        self._hint.grid(row=7, column=0, columnspan=4, sticky="w", padx=12, pady=(4, 10))
        ctk.CTkLabel(self.options_frame, text="Batch preview movie:", anchor="w").grid(
            row=8, column=0, sticky="w", padx=12, pady=6)
        self._batch_preview_var = ctk.StringVar(value="")
        self._batch_preview_menu = ctk.CTkOptionMenu(self.options_frame, variable=self._batch_preview_var,
            values=[""], width=415)
        self._batch_preview_menu.grid(row=8, column=1, columnspan=2, sticky="ew", padx=8, pady=6)
        self._batch_preview_menu.grid_remove()
        self._batch_preview_label = self.options_frame.grid_slaves(row=8, column=0)[0]
        self._batch_preview_label.grid_remove()
        self._batch_preview_paths = {}
        self._on_audio_mode_change()

    def _build_action_buttons(self) -> None:
        self.run_btn = ctk.CTkButton(
            self.buttons_frame,
            text="Add / Replace Movie Audio",
            command=self._run,
            font=ctk.CTkFont(size=13, weight="bold"),
            height=38,
        )
        self.run_btn.grid(row=0, column=0, padx=(0, 6), pady=8, sticky="ew")
        self.stop_btn = ctk.CTkButton(
            self.buttons_frame,
            text="Stop (only while running)",
            command=self._stop,
            state="disabled",
            fg_color="#565656",  # neutral: idle is NOT an emergency
            hover_color="#9E352C",
            text_color_disabled="#BDBDBD",
        )
        self.stop_btn.grid(row=0, column=1, padx=6, pady=8, sticky="ew")
        self.play_source_btn = ctk.CTkButton(
            self.buttons_frame, text="Play Selected Movie",
            command=self._play_source,
            fg_color="#336B92", height=34,
        )
        self.play_source_btn.grid(row=1, column=0, padx=(0, 6), pady=(2, 8), sticky="ew")
        self.play_result_btn = ctk.CTkButton(
            self.buttons_frame, text="Play New Movie",
            command=self._play_result, state="disabled",
            fg_color="#336B92", height=34,
        )
        self.play_result_btn.grid(row=1, column=1, padx=6, pady=(2, 8), sticky="ew")
        self.open_output_btn = ctk.CTkButton(
            self.buttons_frame, text="Open Output Folder",
            command=self._open_output, state="disabled", height=34,
        )
        self.open_output_btn.grid(row=1, column=2, padx=6, pady=(2, 8), sticky="ew")
        self.buttons_frame.grid_columnconfigure((0, 1, 2), weight=1)
        self._update_play_buttons()

    def _apply_mode_from_env(self) -> None:
        requested = (os.environ.get("YT_ADD_SOUND_MODE") or "").strip().lower()
        if requested == "batch":
            self._mode_var.set("Batch folder")
            self._on_mode_change()

    def _on_mode_change(self) -> None:
        if self._mode_var.get() == "Batch folder":
            self._target_label.configure(text="Movies folder:")
            self._hint.configure(
                text="Batch mode processes the existing movies in this folder, saving new copies."
            )
        else:
            self._target_label.configure(text="Movie file:")
            self._hint.configure(
                text="The existing movie is never overwritten."
            )
        self._on_audio_mode_change()
        if hasattr(self, "_batch_preview_menu"):
            if self._mode_var.get() == "Batch folder":
                self._batch_preview_menu.grid()
                self._batch_preview_label.grid()
                self._refresh_batch_previews()
            else:
                self._batch_preview_menu.grid_remove()
                self._batch_preview_label.grid_remove()
        if hasattr(self, "play_source_btn"):
            self._update_play_buttons()

    def _on_target_changed(self) -> None:
        # A changed source must not leave a stale result ready to play.
        self._last_output_movie = ""
        if self._mode_var.get() == "Batch folder" and hasattr(self, "_batch_preview_menu"):
            self._refresh_batch_previews()
        if hasattr(self, "play_source_btn"):
            self._update_play_buttons()

    def _refresh_batch_previews(self):
        path = self._target_var.get().strip()
        videos = list_video_files(path, recursive=False, include_processed=True) if os.path.isdir(path) else []
        self._batch_preview_paths = {os.path.basename(v) + " | " + str(i): v for i, v in enumerate(videos)}
        labels = list(self._batch_preview_paths)
        self._batch_preview_menu.configure(values=labels or ["(no MP4s found)"])
        if self._batch_preview_var.get() not in self._batch_preview_paths:
            self._batch_preview_var.set(labels[0] if labels else "(no MP4s found)")

    def _update_play_buttons(self) -> None:
        target = (self._target_var.get() or "").strip()
        single = self._mode_var.get() == "Single movie"
        can_preview = (single and os.path.isfile(target)) or (not single and
            os.path.isfile(self._batch_preview_paths.get(self._batch_preview_var.get(), "")))
        self.play_source_btn.configure(state="normal" if can_preview else "disabled")
        self.play_result_btn.configure(state="normal" if os.path.isfile(self._last_output_movie) or self._batch_outputs else "disabled")
        self.open_output_btn.configure(state="normal" if os.path.isfile(self._last_output_movie) else "disabled")

    def _play_source(self) -> None:
        if self._mode_var.get() == "Batch folder":
            self._play_file(self._batch_preview_paths.get(self._batch_preview_var.get(), ""))
        else:
            self._play_file(self._target_var.get().strip())

    def _play_result(self) -> None:
        if self._batch_outputs and self._mode_var.get() == "Batch folder":
            from tkinter import simpledialog
            names = "\n".join(f"{i+1}: {os.path.basename(path)}" for i, path in enumerate(self._batch_outputs))
            index = simpledialog.askinteger("Play Batch Result", "Choose a result number:\n" + names[:1500],
                                         parent=self, minvalue=1, maxvalue=len(self._batch_outputs))
            if index is not None:
                self._play_file(self._batch_outputs[index-1])
        else:
            self._play_file(self._last_output_movie)

    def _open_output(self) -> None:
        if not os.path.isfile(self._last_output_movie):
            messagebox.showerror("No output movie", "No completed output is available yet.", parent=self)
            return
        folder = os.path.dirname(self._last_output_movie)
        try:
            if sys.platform == "win32":
                os.startfile(folder)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", folder])
            else:
                subprocess.Popen(["xdg-open", folder])
        except Exception as exc:
            messagebox.showerror("Open output folder failed", str(exc), parent=self)

    def _play_file(self, path: str) -> None:
        try:
            open_in_default_player(path)
        except Exception as exc:
            messagebox.showerror("Cannot play movie", str(exc), parent=self)

    def _set_running(self, running: bool) -> None:
        self._running = running
        self.run_btn.configure(state="disabled" if running else "normal")
        self.stop_btn.configure(
            state="normal" if running else "disabled",
            text="Stop Processing" if running else "Stop (only while running)",
            fg_color="#C0392B" if running else "#565656",
        )

    def _on_audio_mode_change(self) -> None:
        selected = (self._audio_mode_var.get() == "Use selected audio for all"
                    and self._mix_mode_var.get() != "Remove all audio")
        state = "normal" if selected else "disabled"
        try:
            self._audio_entry.configure(state=state)
            self._audio_browse.configure(state=state)
            remove = self._mix_mode_var.get() == "Remove all audio"
            self.run_btn.configure(text="Remove Music / Audio" if remove else "Add / Replace Movie Audio")
            if remove:
                self._hint.configure(text="Remove all sound from a NEW copy (*_no_audio.mp4). The original is untouched.")
            else:
                self._hint.configure(text="Save a NEW *_with_audio.mp4 file. The original movie is never changed.")
        except Exception:
            pass

    def _browse_target(self) -> None:
        if self._mode_var.get() == "Batch folder":
            folder = filedialog.askdirectory(title="Select folder containing movie files")
            if folder:
                self._target_var.set(folder)
                _cfg_set(LAST_VIDEO_FOLDER=folder)
            return
        exts = " ".join(f"*{e}" for e in sorted(VIDEO_EXTS))
        path = filedialog.askopenfilename(title="Select movie file", filetypes=[("Video", exts), ("All files", "*.*")])
        if path:
            self._target_var.set(path)
            _cfg_set(LAST_VIDEO_PATH=path, LAST_VIDEO_FOLDER=os.path.dirname(path))

    def _browse_audio(self) -> None:
        exts = " ".join(f"*{e}" for e in sorted(AUDIO_EXTS))
        path = filedialog.askopenfilename(title="Select audio file", filetypes=[("Audio", exts), ("All files", "*.*")])
        if path:
            self._audio_var.set(path)
            _cfg_set(LAST_AUDIO_PATH=path, AUDIO_DIR=os.path.dirname(path))

    def _browse_output(self) -> None:
        folder = filedialog.askdirectory(title="Select output folder")
        if folder:
            self._output_var.set(folder)
            _cfg_set(OUTPUT_DIR=folder)

    def _stop(self) -> None:
        self._stop_event.set()
        self.set_status("Stopping...")
        self.log("Stop requested...", "info")

    def _fade_seconds(self) -> float:
        try:
            return max(0.0, float((self._fade_var.get() or "2.0").strip()))
        except Exception:
            return 2.0

    def _run(self) -> None:
        target = (self._target_var.get() or "").strip()
        if not target:
            messagebox.showerror("Missing target", "Select a movie file or batch folder first.")
            return
        output_dir = (self._output_var.get() or "").strip() or None
        audio_mode = self._audio_mode_var.get()
        selected_audio = (self._audio_var.get() or "").strip()
        if self._mix_mode_var.get() != "Remove all audio" and audio_mode == "Use selected audio for all" and not selected_audio:
            messagebox.showerror("Missing audio", "Choose an audio file or switch to auto-detect audio.")
            return
        if output_dir and not os.path.isdir(output_dir):
            try:
                os.makedirs(output_dir, exist_ok=True)
            except Exception as exc:
                messagebox.showerror("Output folder", f"Could not create output folder:\n{output_dir}\n\n{exc}")
                return

        _cfg_set(
            OUTPUT_DIR=output_dir or _cfg_get("OUTPUT_DIR", ""),
            LAST_VIDEO_PATH=target if os.path.isfile(target) else _cfg_get("LAST_VIDEO_PATH", ""),
            LAST_VIDEO_FOLDER=target if os.path.isdir(target) else os.path.dirname(target),
            LAST_AUDIO_PATH=selected_audio or _cfg_get("LAST_AUDIO_PATH", ""),
            MAKE_SHOW_AUDIO_FADE_SEC=self._fade_seconds(),
        )

        self.clear_log()
        self.show_progress()
        self.set_status("Updating movie audio...")
        self._set_running(True)
        self._last_output_movie = ""
        self._batch_outputs = []
        self._update_play_buttons()
        self._stop_event.clear()
        chosen_action = self._mix_mode_var.get()
        selected_mode = self._audio_mode_var.get()
        fade_seconds = self._fade_seconds()
        batch_mode = self._mode_var.get() == "Batch folder"
        threading.Thread(target=self._worker,
                         args=(target, selected_audio, output_dir, chosen_action,
                               selected_mode, fade_seconds, batch_mode), daemon=True).start()

    def _worker(self, target: str, selected_audio: str, output_dir: str | None,
                chosen_action: str, selected_mode: str, fade_seconds: float, batch: bool) -> None:
        summary = AudioRunSummary()
        try:
            if batch:
                videos = list_video_files(target, recursive=False,
                                          include_processed=chosen_action == "Remove all audio")
                if not videos:
                    summary.errors.append(f"No supported movie files found in: {target}")
                    summary.failed = 1
                    self.log(summary.errors[-1], "error")
                    return
            else:
                if not os.path.isfile(target):
                    summary.failed = 1
                    summary.errors.append(f"Selected movie does not exist: {target}")
                    self.log(summary.errors[-1], "error")
                    return
                videos = [target]

            summary.total = len(videos)
            self.log(f"Found {len(videos)} movie file(s).", "info")
            mode = "mix" if chosen_action.startswith("Mix") else "replace"
            use_selected = selected_mode == "Use selected audio for all"

            for idx, video in enumerate(videos, 1):
                if self._stop_event.is_set():
                    summary.stopped = True
                    break
                self.set_status(f"Processing {idx}/{len(videos)}")
                self.log(f"\n{idx}/{len(videos)}  {os.path.basename(video)}", "header")

                if chosen_action == "Remove all audio":
                    result = remove_audio_from_video(
                        video_path=video, output_dir=output_dir, overwrite=False, stop_event=self._stop_event,
                    )
                else:
                    audio = selected_audio if use_selected else detect_audio_for_video(video)
                    if not audio:
                        summary.skipped += 1
                        self.log("Skipped: no matching/same-folder audio found.", "info")
                        continue
                    self.log(f"Audio: {os.path.basename(audio)}", "info")
                    result = add_audio_to_video(
                        video_path=video, audio_path=audio,
                        output_path=default_output_path(video, output_dir),
                        mode=mode, fade_sec=fade_seconds, overwrite=False, stop_event=self._stop_event,
                    )
                if result.ok and os.path.isfile(result.output_path) and os.path.getsize(result.output_path) > 0:
                    summary.done += 1
                    summary.outputs.append(result.output_path)
                    self.log(f"Saved new movie: {result.output_path}", "success")
                else:
                    summary.failed += 1
                    reason = result.error or "Processing returned success without a saved movie file."
                    summary.errors.append(f"{os.path.basename(video)}: {reason}")
                    self.log(f"Failed: {reason}", "error")

            summary.stopped = summary.stopped or self._stop_event.is_set()
            label, _ = describe_completion(summary)
            self.log(f"{label}. Created={summary.done}  Skipped={summary.skipped}  Failed={summary.failed}",
                     "success" if summary.done and not summary.failed and not summary.skipped and not summary.stopped else "info")
        except ProcessStopped:
            summary.stopped = True
            self.log("Audio processing stopped. Completed results were kept.", "info")
        except Exception as exc:
            import traceback
            summary.failed += 1
            summary.errors.append(str(exc))
            self.log(f"Error: {exc}", "error")
            self.log(traceback.format_exc(), "error")
        finally:
            self.post_ui(self._finish, summary)

    def _finish(self, summary: AudioRunSummary) -> None:
        self.hide_progress()
        self._set_running(False)
        self._last_output_movie = summary.outputs[-1] if summary.outputs else ""
        self._batch_outputs = list(summary.outputs) if self._mode_var.get() == "Batch folder" else []
        self._update_play_buttons()
        label, message = describe_completion(summary)
        self.log(message, "success" if summary.done and not summary.failed else "error")
        outcome = ("warning" if summary.failed or summary.skipped or summary.stopped
                   else "success" if summary.done else "info")
        self.set_feedback(outcome, f"{label}: {summary.done} movie(s) created, "
            f"{summary.skipped} skipped, {summary.failed} failed. See log for details.")



if __name__ == "__main__":
    try:
        install_global_crash_handler(
            tool="add_sound_gui",
            out_dir=SCRIPTS_DIR,
            log_path=os.path.join(SCRIPTS_DIR, "launcher_log.txt"),
        )
    except Exception:
        pass
    app = AddSoundGui()
    app.mainloop()
