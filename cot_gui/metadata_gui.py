"""
cot_gui/metadata_gui.py
Local metadata editor — create/review saved local drafts with advanced legacy modes

Modes A (one-by-one) and B (selective) use input() — launched in terminal.
Mode C (batch) is automatic — runs in GUI thread with stdout capture.
Live YouTube editing is a separate tool under Manage Live.
"""

import os
import sys
import threading
import io

SCRIPTS_DIR = os.environ.get(
    "COT_SCRIPTS_DIR",
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
sys.path.insert(0, SCRIPTS_DIR)

import customtkinter as ctk
from tkinter import filedialog, messagebox
from cot_gui.cot_base_gui import CotBaseWindow, SCRIPTS_DIR, handoff_to_next
from cot_core.launch_utils import launch_interactive_windows
from cot_core.logging_utils import log_exception
from cot_core.crash_utils import install_global_crash_handler
from cot_core.local_metadata_status import saved_draft_movie

try:
    import cot_config as cfg
    cfg.load(gui_mode=True)
    HAS_CONFIG = True
except ImportError:
    HAS_CONFIG = False


class _GuiWriter(io.TextIOBase):
    def __init__(self, log_fn):
        self._log_fn = log_fn
        self._buf = ""
    def write(self, s):
        self._buf += s
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if line.strip():
                self._log_fn(line, "normal")
        return len(s)
    def flush(self):
        if self._buf.strip():
            self._log_fn(self._buf, "normal")
            self._buf = ""


class MetadataGui(CotBaseWindow):
    def __init__(self):
        super().__init__(
            title="Local Metadata — Create / Edit",
            subtitle="Draft titles, descriptions & tags on this computer",
            width=860, height=600,
        )
        self._stop_event = threading.Event()
        self._running_advanced = False
        self._build_options()
        self._build_action_buttons()
        project = (os.environ.get("COT_PROJECT_PATH") or "").strip()
        movie = (os.environ.get("COT_MOVIE_PATH") or "").strip()
        if project and os.path.isdir(project):
            self._committed_source = project
            self._root_var.set(project)
            self.log(f"Received selected source folder: {project}", "info")
        if movie and os.path.isfile(movie):
            self._movie_var.set(movie)
        self._refresh_upload_state()

    def _can_navigate(self):
        if self._running_advanced:
            messagebox.showwarning("Metadata operation running",
                "Press Stop Batch / Refresh and wait for completion before leaving.", parent=self)
            return False
        return super()._can_navigate()

    def _build_options(self):
        self.options_frame.grid_columnconfigure(0, weight=0)
        self.options_frame.grid_columnconfigure(1, weight=1)
        self.options_frame.grid_columnconfigure(2, weight=0)
        ctk.CTkLabel(
            self.options_frame, text="LOCAL VIDEO METADATA",
            font=ctk.CTkFont(size=13, weight="bold"), anchor="w"
        ).grid(row=0, column=0, columnspan=3, sticky="w", padx=12, pady=(12, 2))
        ctk.CTkLabel(
            self.options_frame,
            text="Create a new local draft, or review and edit one you already saved. Nothing here changes YouTube.",
            anchor="w", text_color="gray", wraplength=770,
        ).grid(row=1, column=0, columnspan=3, sticky="ew", padx=12, pady=(0, 10))

        ctk.CTkLabel(self.options_frame, text="1. Source Folder (photos/clips):", anchor="w"
                     ).grid(row=2, column=0, sticky="w", padx=12, pady=6)
        last_trip = cfg.get("LAST_PROJECT_FOLDER", "") if HAS_CONFIG else ""
        default_root = last_trip if last_trip and os.path.isdir(last_trip) else ""
        self._committed_source = default_root
        self._root_var = ctk.StringVar(value=default_root)
        source_entry = ctk.CTkEntry(self.options_frame, textvariable=self._root_var)
        source_entry.grid(row=2, column=1, sticky="ew", padx=8, pady=6)
        source_entry.bind("<Return>", lambda _event: self._commit_source(self._root_var.get()))
        ctk.CTkButton(self.options_frame, text="Browse Source Folder", width=145,
                      command=self._browse_root
                      ).grid(row=2, column=2, padx=(4, 12), pady=6)

        ctk.CTkLabel(self.options_frame, text="2. Finished Movie (draft optional):", anchor="w"
                     ).grid(row=3, column=0, sticky="w", padx=12, pady=6)
        self._movie_var = ctk.StringVar(value="")
        ctk.CTkEntry(self.options_frame, textvariable=self._movie_var
                     ).grid(row=3, column=1, sticky="ew", padx=8, pady=6)
        ctk.CTkButton(self.options_frame, text="Browse Finished MP4", width=145,
                      command=self._browse_movie
                      ).grid(row=3, column=2, padx=(4, 12), pady=6)
        self._movie_status = ctk.StringVar(value="Draft metadata first if needed. Upload requires an existing MP4 with SAVED metadata.")
        ctk.CTkLabel(
            self.options_frame, textvariable=self._movie_status,
            anchor="w", text_color="gray", wraplength=770,
        ).grid(row=4, column=0, columnspan=3, sticky="ew", padx=12, pady=(0, 10))

        # Batch and old interactive modes remain available without cluttering
        # the everyday create/review path or silently auto-saving LLM drafts.
        ctk.CTkButton(self.options_frame, text="Batch Metadata for Finished MP4s — Browse Folder",
                      command=self._browse_finished_folder).grid(
            row=5, column=0, columnspan=3, sticky="ew", padx=12, pady=(0, 8))
        self._mode_var = ctk.StringVar(value="C — Batch source folders (auto-save)")
        self._advanced_visible = False
        self._advanced_frame = ctk.CTkFrame(self.options_frame)
        self._advanced_frame.grid(row=6, column=0, columnspan=3, sticky="ew", padx=10, pady=(0, 8))
        self._advanced_frame.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(self._advanced_frame, text="Advanced mode:", anchor="w"
                     ).grid(row=0, column=0, sticky="w", padx=6, pady=7)
        ctk.CTkOptionMenu(
            self._advanced_frame,
            values=[
                "C — Batch source folders (auto-save)",
                "A — One by one (interactive, terminal)",
                "B — Selective (interactive, terminal)",
                "S — Selected folder (interactive, terminal)",
                "T — Refresh thumbnails (CSV only)",
            ], variable=self._mode_var, command=self._mode_changed,
            width=380,
        ).grid(row=0, column=1, sticky="w", padx=6, pady=7)
        self.advanced_run_btn = ctk.CTkButton(
            self._advanced_frame, text=self._action_label_for_mode(self._mode_var.get()),
            command=self._run,
        )
        self.advanced_run_btn.grid(row=1, column=0, columnspan=2, sticky="ew", padx=6, pady=(0, 8))
        ctk.CTkLabel(
            self._advanced_frame,
            text="Batch mode saves generated metadata without per-video approval. Choose it only when intended. "
                 "To review batch metadata, use Batch Metadata for Finished MP4s.",
            anchor="w", text_color="gray", wraplength=730,
        ).grid(row=2, column=0, columnspan=2, sticky="ew", padx=6, pady=(0, 7))
        self._advanced_frame.grid_remove()
        self._root_var.trace_add("write", self._source_changed)
        self._movie_var.trace_add("write", lambda *_: self._refresh_upload_state())

    def _source_changed(self, *_):
        self._refresh_upload_state()

    def _commit_source(self, folder):
        from cot_gui.draft_review import _norm

        folder = folder.strip()
        previous = self._committed_source
        if folder and not os.path.isdir(folder):
            messagebox.showerror("Source folder unavailable", "Choose an existing source folder.", parent=self)
            return False
        changed = bool(previous and _norm(folder) != _norm(previous))
        if changed and self._movie_var.get().strip():
            if not messagebox.askyesno("Change trip source?",
                    "Changing the source clears the finished movie selection for the previous trip. Continue?",
                    parent=self):
                self._root_var.set(previous)
                return False
            self._movie_var.set("")
        self._committed_source = folder
        self._root_var.set(folder)
        return True

    def _browse_root(self):
        current = self._root_var.get().strip()
        configured = cfg.get("PICTURES_DIR", "") if HAS_CONFIG else ""
        start = next((path for path in (current, configured, os.path.expanduser("~"))
                      if path and os.path.isdir(path)), os.path.expanduser("~"))
        folder = filedialog.askdirectory(
            parent=self, initialdir=start, mustexist=True,
            title="Choose SOURCE FOLDER containing photos and clips (NOT an MP4)")
        if folder:
            self._commit_source(folder)

    def _browse_movie(self):
        if not self._commit_source(self._root_var.get()):
            return
        current = self._movie_var.get().strip()
        source = self._root_var.get().strip()
        output = cfg.get("OUTPUT_DIR", "") if HAS_CONFIG else ""
        start = next((path for path in (os.path.dirname(current), output, source,
                                         os.path.expanduser("~")) if path and os.path.isdir(path)),
                     os.path.expanduser("~"))
        movie = filedialog.askopenfilename(
            parent=self, initialdir=start,
            title="Choose EXISTING FINISHED MP4 to upload (not a folder)",
            filetypes=[("MP4 movie", "*.mp4")])
        if movie:
            self._movie_var.set(movie)

    def _saved_metadata(self):
        """Return the matching draft only; never silently create or rewrite one."""
        root = self._root_var.get().strip()
        movie = self._movie_var.get().strip()
        csv_path = cfg.get("CSV_PATH", "") if HAS_CONFIG else ""
        if not csv_path or not os.path.isfile(csv_path):
            return None
        from cot_gui.draft_review import _matching_row, _read_csv
        _, rows = _read_csv(csv_path)
        i = _matching_row(rows, movie, root)
        return rows[i] if i is not None else None

    def _refresh_upload_state(self):
        if not hasattr(self, "upload_next_btn"):
            return
        row = None
        try:
            from cot_gui.draft_review import _norm
            if _norm(self._root_var.get().strip()) != _norm(self._committed_source):
                raise ValueError("Source has not been confirmed")
            row = self._saved_metadata()
            linked_movie = saved_draft_movie(row, self._movie_var.get().strip())
        except Exception:
            linked_movie = ""
        self.upload_next_btn.configure(state="normal" if linked_movie else "disabled")
        if hasattr(self, "_movie_status"):
            if linked_movie:
                self._movie_status.set("READY: the saved draft is linked to the selected MP4. Next: Upload to YouTube.")
            elif row and row.get("review_state") == "pending":
                self._movie_status.set("AI draft saved. Open Create / Edit Local Metadata, review it, and save to enable Upload.")
            elif self._movie_var.get().strip():
                self._movie_status.set("MP4 selected, but metadata not linked. Open Create / Edit Local Metadata, save, then continue.")
            else:
                self._movie_status.set("No MP4 selected. Browse Finished MP4, then save the draft to enable Upload.")

    def _open_next_step(self):
        if not self._commit_source(self._root_var.get()):
            return
        try:
            row = self._saved_metadata()
            movie = saved_draft_movie(row, self._movie_var.get().strip())
            if not movie:
                messagebox.showinfo(
                    "Upload not ready",
                    "Select an existing MP4 and save its metadata in Create / Edit Local Metadata first."
                )
                self._refresh_upload_state()
                return
            handoff_to_next(self, "upload_gui.py", project_path=self._root_var.get().strip(),
                           movie_path=movie, output_dir=os.environ.get("COT_OUTPUT_DIR"))
        except Exception as exc:
            messagebox.showerror("Next Step unavailable", str(exc))

    def _open_local_editor(self):
        if not self._commit_source(self._root_var.get()):
            return
        root = self._root_var.get().strip()
        movie = self._movie_var.get().strip()
        if not ((root and os.path.isdir(root)) or (movie and os.path.isfile(movie))):
            messagebox.showerror("Source or movie required", "Choose a trip source folder or an existing MP4 to edit local metadata.")
            return
        if movie and not os.path.isfile(movie):
            messagebox.showerror("Movie not found", "Choose an existing MP4, or leave the movie field empty to write metadata first.")
            return
        try:
            saved = self._saved_metadata()
            from cot_gui.draft_review import open_draft_review
            open_draft_review(self, movie=movie or None, source=root if os.path.isdir(root) else None,
                target_movie_id=saved.get("movie_id") if saved else None,
                on_saved=self._draft_saved)
        except Exception as exc:
            messagebox.showerror("Local metadata unavailable", str(exc))

    def _draft_saved(self, movie, source):
        if movie and os.path.isfile(movie):
            self._movie_var.set(movie)
        self._refresh_upload_state()
        if self.upload_next_btn.cget("state") == "normal":
            self.set_feedback("success", "Local metadata saved and MP4 linked — Next: Upload to YouTube is ready.")
        else:
            self.set_feedback("warning", "Local metadata saved as a draft. Link a finished MP4 before uploading.")

    @staticmethod
    def _action_label_for_mode(mode):
        letter = (mode or "C")[0].upper()
        if letter == "C":
            return "Generate Batch Metadata (auto-save)"
        if letter == "T":
            return "Refresh Thumbnails"
        return "Run Legacy Interactive Generator"

    def _mode_changed(self, value):
        if hasattr(self, "advanced_run_btn"):
            self.advanced_run_btn.configure(text=self._action_label_for_mode(value))

    def _browse_finished_folder(self):
        from cot_gui.finished_movies import choose_finished_folder, open_finished_movies
        from cot_gui.upload_gui import _upload_log

        folder = choose_finished_folder(self, self._root_var.get().strip())
        if not folder:
            return

        def stage(movie):
            # The handoff closes this window together with its parent once
            # Upload is ready; until then it stays open if Upload fails.
            handoff_to_next(self, "upload_gui.py", upload_selection=[movie],
                            extra_env={"COT_UPLOAD_FOLDER": folder})
            return False

        open_finished_movies(self, folder=folder, csv_path=cfg.get("CSV_PATH", "") if HAS_CONFIG else "",
                             get_upload_log=_upload_log, stage=stage,
                             on_change=self._refresh_upload_state)

    def _toggle_advanced(self):
        self._advanced_visible = not self._advanced_visible
        if self._advanced_visible:
            self._advanced_frame.grid()
        else:
            self._advanced_frame.grid_remove()
        self.advanced_toggle.configure(text=(
            "Hide Batch / Advanced Tools" if self._advanced_visible else "Show Batch / Advanced Tools"
        ))

    def _build_action_buttons(self):
        self.create_btn = ctk.CTkButton(
            self.buttons_frame, text="Create / Edit Local Metadata", command=self._open_local_editor,
            height=40, font=ctk.CTkFont(size=13, weight="bold"),
        )
        self.create_btn.grid(row=0, column=0, columnspan=3, pady=8, sticky="ew")
        self.upload_next_btn = ctk.CTkButton(
            self.buttons_frame, text="Next: Upload to YouTube",
            command=self._open_next_step, state="disabled",
        )
        self.upload_next_btn.grid(row=1, column=0, columnspan=3, padx=0, pady=(0, 8), sticky="ew")
        self.stop_btn = ctk.CTkButton(
            self.buttons_frame, text="Stop Batch / Refresh", command=self._stop_advanced,
            state="disabled", fg_color=("#B0B0B0", "#555555"),
        )
        self.stop_btn.grid(row=3, column=0, columnspan=3, padx=6, pady=(0, 8), sticky="ew")
        self.advanced_toggle = ctk.CTkButton(
            self.buttons_frame, text="Show Batch / Advanced Tools",
            command=self._toggle_advanced,
            fg_color="transparent", border_width=1,
        )
        self.advanced_toggle.grid(row=2, column=0, columnspan=2, padx=(0, 6), pady=(0, 8), sticky="ew")
        ctk.CTkButton(
            self.buttons_frame, text="Clear Log", fg_color="transparent", border_width=1,
            command=self.clear_log,
        ).grid(row=2, column=2, padx=(6, 0), pady=(0, 8), sticky="ew")

    def _set_advanced_running(self, running):
        self._running_advanced = running
        self.stop_btn.configure(state="normal" if running else "disabled",
                                fg_color="#B91C1C" if running else ("#B0B0B0", "#555555"))
        self.advanced_run_btn.configure(state="disabled" if running else "normal")

    def _stop_advanced(self):
        if not self._running_advanced:
            return
        self._stop_event.set()
        self.stop_btn.configure(state="disabled", fg_color=("#B0B0B0", "#555555"))
        self.set_status("Stop requested; waiting for current folder or request to finish…")
        self.log("Stop requested; current LLM request may finish. No further folders will start.", "info")

    def _run(self):
        """Advanced batch and legacy modes only; ordinary drafts use the editor."""
        root = self._root_var.get().strip()
        mode_letter = self._mode_var.get()[0]
        if not root or not os.path.isdir(root):
            messagebox.showerror("No Source Folder", "For batch choose the parent folder; otherwise select the individual trip folder.")
            return
        if mode_letter in ("S", "A", "B"):
            self._launch_interactive(mode_letter, root)
            return
        if mode_letter == "T":
            self.clear_log()
            self.show_progress()
            self.set_status("Refreshing thumbnails...")
            self._stop_event.clear()
            self._operation_failed = False
            self._set_advanced_running(True)
            threading.Thread(target=self._run_refresh_thumbnails,
                             args=(root,), daemon=True).start()
            return
        if not messagebox.askyesno(
            "Batch metadata auto-save",
            "Batch mode generates and saves metadata for multiple folders WITHOUT individual review. Continue?",
        ):
            return
        self.clear_log()
        self.show_progress()
        self.set_status("Generating metadata (batch)...")
        self._stop_event.clear()
        self._operation_failed = False
        self._set_advanced_running(True)
        self.log(f"Batch metadata root: {root}", "info")
        threading.Thread(target=self._run_batch, args=(root,), daemon=True).start()


    def _run_refresh_thumbnails(self, root):
        old_stdout = sys.stdout
        sys.stdout = _GuiWriter(self.log)
        try:
            from cot_core.metadata_core import run_refresh_thumbnails
            run_refresh_thumbnails(
                root,
                reload_module=True,
                log_cb=lambda s: self.log(s, "info"),
                cancel_event=self._stop_event,
            )
            if not self._stop_event.is_set():
                self.log("Thumbnail refresh complete.", "success")
        except Exception as e:
            import traceback
            self._operation_failed = True
            self.log(f"Error: {e}", "error")
            self.log(traceback.format_exc(), "error")
        finally:
            sys.stdout = old_stdout
            self.post_ui(self._finish)

    def _launch_interactive(self, mode_letter, root):
        """Launch interactive modes in a terminal window."""
        meta_path = os.path.join(SCRIPTS_DIR, "youtube_meta.py")
        if not os.path.isfile(meta_path):
            messagebox.showerror("Not found",
                                 f"youtube_meta.py not found in:\n{SCRIPTS_DIR}")
            return

        runner = os.path.join(SCRIPTS_DIR, "_meta_runner.py")
        fn_map = {"A": "mode_one_by_one", "B": "mode_selective", "S": "generate_metadata_for_folder"}
        fn = fn_map[mode_letter]

        try:
            with open(runner, "w", encoding="utf-8") as f:
                f.write("import sys, os\n")
                f.write(f"sys.path.insert(0, r'{SCRIPTS_DIR}')\n")
                f.write(f"os.chdir(r'{SCRIPTS_DIR}')\n")
                f.write("import youtube_meta\n")
                import json as _json
                f.write(f"root = {_json.dumps(root)}\n")
                f.write(f"youtube_meta.{fn}(root)\n")
                f.write("input('\\nDone. Press Enter to close...')\n")
        except Exception as e:
            messagebox.showerror("Error", f"Could not write runner:\n{e}")
            return

        bat = os.path.join(SCRIPTS_DIR, "_meta_launcher.bat")
        py_exe = sys.executable.replace("pythonw.exe", "python.exe")

        ok = launch_interactive_windows(
            title=f"Metadata — Mode {mode_letter}",
            cmd=[py_exe, runner],
            cwd=SCRIPTS_DIR,
            env=os.environ.copy(),
            bat_path=bat,
            log_path=os.path.join(SCRIPTS_DIR, "launcher_log.txt"),
        )

        self.log(f"Launching Mode {mode_letter} in terminal window...", "info")
        if not ok:
            messagebox.showerror("Launch Error", "Failed to open terminal (see launcher_log.txt).")


    def _run_single(self, root):
        writer = _GuiWriter(self.log)
        old_stdout = sys.stdout
        sys.stdout = writer
        try:
            import youtube_meta
            youtube_meta.mode_single_auto(root)
            self.log("Single-folder metadata completed.", "success")
        except Exception as exc:
            self._operation_failed = True
            self.log(f"Metadata failed: {exc}", "error")
        finally:
            writer.flush()
            sys.stdout = old_stdout
            self.post_ui(self._finish)

    def _run_batch(self, root):
        """Mode C — batch, no input() calls."""
        old_stdout = sys.stdout
        sys.stdout = _GuiWriter(self.log)
        try:
            from cot_core.metadata_core import run_batch_metadata
            run_batch_metadata(
                root,
                reload_module=True,
                log_cb=lambda s: self.log(s, "info"),
                cancel_event=self._stop_event,
            )
            if not self._stop_event.is_set():
                self.log("Batch metadata generation complete.", "success")
        except Exception as e:
            import traceback
            self._operation_failed = True
            self.log(f"Error: {e}", "error")
            self.log(traceback.format_exc(), "error")
        finally:
            sys.stdout = old_stdout
            self.post_ui(self._finish)

    def _run_review(self):
        """Review & Edit Live — always interactive, open in terminal."""
        meta_path = os.path.join(SCRIPTS_DIR, "youtube_meta.py")
        if not os.path.isfile(meta_path):
            messagebox.showerror("Not found",
                                 f"youtube_meta.py not found in:\n{SCRIPTS_DIR}")
            return

        runner = os.path.join(SCRIPTS_DIR, "_review_runner.py")
        try:
            with open(runner, "w", encoding="utf-8") as f:
                f.write("import sys, os\n")
                f.write(f"sys.path.insert(0, r'{SCRIPTS_DIR}')\n")
                f.write(f"os.chdir(r'{SCRIPTS_DIR}')\n")
                f.write("import youtube_meta\n")
                f.write("youtube_meta.mode_review_live()\n")
                f.write("input('\\nDone. Press Enter to close...')\n")
        except Exception as e:
            messagebox.showerror("Error", f"Could not write runner:\n{e}")
            return

        bat = os.path.join(SCRIPTS_DIR, "_review_launcher.bat")
        py_exe = sys.executable.replace("pythonw.exe", "python.exe")

        ok = launch_interactive_windows(
            title="Review and Edit Live",
            cmd=[py_exe, runner],
            cwd=SCRIPTS_DIR,
            env=os.environ.copy(),
            bat_path=bat,
            log_path=os.path.join(SCRIPTS_DIR, "launcher_log.txt"),
        )

        self.log("Launching Review and Edit Live in terminal window...", "info")
        if not ok:
            messagebox.showerror("Launch Error", "Failed to open terminal (see launcher_log.txt).")


    def _finish(self):
        self.hide_progress()
        self._set_advanced_running(False)
        failed = getattr(self, "_operation_failed", False)
        kind = "error" if failed else "warning" if self._stop_event.is_set() else "success"
        self.set_feedback(kind,
            "Metadata operation failed — review the log" if failed else
            "Metadata operation stopped" if self._stop_event.is_set() else
            "Metadata operation finished — review the saved draft(s) before uploading")


if __name__ == "__main__":
    try:
        install_global_crash_handler(
            tool="metadata_gui",
            out_dir=SCRIPTS_DIR,
            log_path=os.path.join(SCRIPTS_DIR, "launcher_log.txt"),
        )
    except Exception:
        pass
    app = MetadataGui()
    app.mainloop()
