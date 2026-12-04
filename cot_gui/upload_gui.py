"""Safe, explicit YouTube uploader. Nothing is uploaded without a selected MP4."""
from __future__ import annotations
import io
import json
import os
import sys
import threading
import queue
import re

SCRIPTS_DIR = os.environ.get("COT_SCRIPTS_DIR", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, SCRIPTS_DIR)

import customtkinter as ctk
from tkinter import filedialog, messagebox
from cot_gui.cot_base_gui import CotBaseWindow, handoff_to_next, bring_dialog_to_front
from cot_core.crash_utils import install_global_crash_handler
from cot_core.window_geometry import fit_dialog_to_screen
from cot_core.upload_selection import (pending_items, validated_selection,
                                       draft_upload_statuses, pending_diagnostics,
                                       pending_diagnostics_message)
from cot_core.upload_options import validate_upload_options
from cot_core.upload_identity import normal_path
from cot_core.upload_core import is_quota_error

try:
    import cot_config as cfg
    cfg.load(gui_mode=True)
except Exception:
    cfg = None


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


def _config_value(key, default=""):
    try:
        return str(cfg.get(key, default) or default) if cfg else default
    except Exception:
        return default


def _declaration_defaults_path():
    from cot_core.settings_store import settings_dir
    return str(settings_dir() / "upload_declarations.json")


def _load_declaration_defaults():
    """Last audience/disclosure/license choices; approval is still required each time."""
    try:
        with open(_declaration_defaults_path(), encoding="utf-8") as stream:
            data = json.load(stream)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_declaration_defaults(values):
    try:
        path = _declaration_defaults_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(values, stream)
    except (OSError, ValueError):
        pass


def _upload_log():
    path = _config_value("UPLOAD_LOG") or os.path.join(_config_value("OUTPUT_DIR"), "upload_log.json")
    if path and os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as stream:
                data = json.load(stream)
            if not isinstance(data, dict):
                raise ValueError('Upload history is not a JSON object')
            return data
        except (OSError, ValueError) as exc:
            raise RuntimeError('Upload history cannot be read — uploads disabled until resolved: ' + str(exc)) from exc
    return {}


class UploadGui(CotBaseWindow):
    def __init__(self):
        super().__init__(
            title="Upload Selected Movies to YouTube",
            subtitle="Review each movie and its metadata; choose visibility explicitly",
            width=940, height=820, scroll_options=True,
        )
        self._running = False
        self._stop_event = threading.Event()
        self._worker_events = queue.Queue()
        self._handoff_used = False
        self._items = []
        self._checked = {}
        self._excluded_drafts = []
        self._finished_folder = os.environ.pop("COT_UPLOAD_FOLDER", "")
        self._build_options()
        self._build_action_buttons()
        self._layout_job = None
        self.bind("<Configure>", self._queue_form_size, add="+")
        self._refresh_candidates()
        self.after(300, self._load_status)

    def _build_options(self):
        self.options_frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            self.options_frame, text="STEP 1 — Check the movies to upload",
            font=ctk.CTkFont(size=13, weight="bold"), anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(10, 5))
        self._count = ctk.StringVar(value="Loading saved drafts...")
        ctk.CTkLabel(self.options_frame, textvariable=self._count, anchor="w",
                     justify="left", wraplength=830).grid(
            row=1, column=0, sticky="ew", padx=12,
        )
        self._movie_list = ctk.CTkScrollableFrame(self.options_frame, height=48)
        self._movie_list.grid(row=2, column=0, sticky="ew", padx=12, pady=6)
        self._movie_list.grid_columnconfigure(0, weight=1)
        select_tools = ctk.CTkFrame(self.options_frame, fg_color="transparent")
        select_tools.grid(row=3, column=0, sticky="ew", padx=12)
        select_tools.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkButton(select_tools, text="Refresh Movies", command=self._refresh_candidates, width=120).grid(row=0, column=0, sticky="ew", padx=3, pady=2)
        ctk.CTkButton(select_tools, text="Open Local Metadata / Link MP4",
                      command=self._open_local_metadata, width=205).grid(row=0, column=1, sticky="ew", padx=3, pady=2)
        ctk.CTkButton(select_tools, text="Clear Selection", command=self._clear_selection, width=125,
                      fg_color="transparent", border_width=1).grid(row=1, column=0, sticky="ew", padx=3, pady=2)
        ctk.CTkButton(select_tools, text="Play Selected Movie", command=self._play_selected_movie,
                      width=155).grid(row=1, column=1, sticky="ew", padx=3, pady=2)
        ctk.CTkButton(select_tools, text="Browse Finished Movies Folder",
                      command=self._browse_finished_folder).grid(
            row=2, column=0, sticky="ew", padx=3, pady=2)
        ctk.CTkButton(select_tools, text="Show All Saved Movies",
                      command=self._show_all_movies).grid(row=2, column=1, sticky="ew", padx=3, pady=2)
        self._privacy_var = ctk.StringVar(value="Private")
        privacy_frame = ctk.CTkFrame(self.options_frame, fg_color="transparent")
        privacy_frame.grid(row=4, column=0, sticky="ew", padx=12, pady=(8, 2))
        ctk.CTkLabel(privacy_frame, text="YouTube visibility for selected movie(s):").pack(side="left", padx=(0, 10))
        ctk.CTkOptionMenu(privacy_frame, variable=self._privacy_var,
                          values=["Private", "Unlisted", "Public"],
                          command=lambda _value: self._reset_approval(), width=160).pack(side="left")
        ctk.CTkLabel(self.options_frame, text="STEP 2 — YouTube upload settings",
                     anchor="w", font=ctk.CTkFont(weight="bold")).grid(row=5, column=0, sticky="w", padx=12, pady=(8, 3))
        declarations = ctk.CTkFrame(self.options_frame)
        declarations.grid(row=6, column=0, sticky="ew", padx=12, pady=4)
        declarations.grid_columnconfigure(1, weight=1)
        self._audience_var = ctk.StringVar(value="Choose audience")
        self._altered_var = ctk.StringVar(value="Choose disclosure")
        self._license_var = ctk.StringVar(value="Choose license")
        paid_default = _config_value("YT_PAID_PROMO", "False").strip().casefold() in {"true", "yes", "1"}
        self._paid_var = ctk.StringVar(value=("Yes — contains paid promotion" if paid_default
                                              else "No — no paid promotion"))
        declarations_values = [
            ("Audience — made for kids?", self._audience_var, ["Choose audience", "Yes — made for kids", "No — not made for kids"]),
            ("Realistic altered / AI-created content?", self._altered_var,
             ["Choose disclosure", "Yes — disclosure required", "No — no realistic altered content"]),
            ("Copyright license", self._license_var,
             ["Choose license", "Standard YouTube License", "Creative Commons — Attribution"]),
            ("Paid promotion / sponsorship?", self._paid_var,
             ["No — no paid promotion", "Yes — contains paid promotion"]),
        ]
        self._declaration_controls = {}
        saved_defaults = _load_declaration_defaults()
        for key, (label, var, choices) in zip(
                ("audience", "altered_content", "license", "paid_promotion"), declarations_values):
            if key != "paid_promotion" and saved_defaults.get(key) in choices[1:]:
                var.set(saved_defaults[key])
        for i, (key, (label, var, choices)) in enumerate(zip(
                ("audience", "altered_content", "license", "paid_promotion"), declarations_values)):
            ctk.CTkLabel(declarations, text=label, anchor="w").grid(row=i, column=0, sticky="w", padx=8, pady=5)
            menu = ctk.CTkOptionMenu(declarations, variable=var, values=choices,
                                     command=lambda _selection: self._reset_approval(), width=235)
            menu.grid(row=i, column=1, sticky="w", padx=8, pady=3)
            self._declaration_controls[key] = menu
        self._embedding_var = ctk.BooleanVar(value=True)
        self._stats_var = ctk.BooleanVar(value=True)
        extra = ctk.CTkFrame(self.options_frame, fg_color="transparent")
        extra.grid(row=7, column=0, sticky="w", padx=12, pady=3)
        ctk.CTkCheckBox(extra, text="Allow embedding", variable=self._embedding_var,
                        command=self._reset_approval).pack(side="left", padx=6)
        ctk.CTkCheckBox(extra, text="Show public statistics", variable=self._stats_var,
                        command=self._reset_approval).pack(side="left", padx=6)
        ctk.CTkLabel(self.options_frame,
            text="AI-generated title/description alone does not mean the movie contains realistic altered or synthetic scenes.",
            wraplength=860, anchor="w", text_color="gray").grid(row=8, column=0, sticky="w", padx=16, pady=(0, 5))
        self._approval = ctk.BooleanVar(value=False)
        self._approval_box = ctk.CTkCheckBox(
            self.options_frame,
            text="I reviewed the selected movies, metadata, and upload settings.",
            variable=self._approval,
        )
        self._approval_box.grid(row=9, column=0, sticky="w", padx=16, pady=8)
        self._dryrun_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(self.options_frame, text="Dry run: show exact selected uploads, without contacting YouTube",
                        variable=self._dryrun_var).grid(row=10, column=0, sticky="w", padx=16, pady=(0, 8))

    def _queue_form_size(self, event=None):
        if (event is None or event.widget is self) and self._layout_job is None:
            self._layout_job = self.after_idle(self._resize_upload_form)

    def _resize_upload_form(self):
        unscale = self.options_frame._reverse_widget_scaling
        movie_height = sum(unscale(row.winfo_reqheight()) + 8
                           for row in self._movie_list.winfo_children())
        list_height = max(36, min(190, round(movie_height)))
        self._movie_list.configure(height=list_height)
        self.update_idletasks()
        form_height = unscale(self.options_frame.winfo_reqheight())
        reserved = sum(unscale(child.winfo_reqheight())
                       for child in self.grid_slaves() if int(child.grid_info()["row"]) in (0, 2, 5))
        available = max(100, unscale(self.winfo_height()) - reserved - 88)
        self.options_frame.configure(height=max(100, min(round(form_height), round(available))))
        self._layout_job = None

    def _show_upload_field(self, control, message):
        def reveal():
            canvas = self.options_frame._parent_canvas
            bounds = canvas.bbox("all")
            if bounds:
                target = control.winfo_rooty() - self.options_frame.winfo_rooty()
                scroll_height = bounds[3] - bounds[1]
                if scroll_height > canvas.winfo_height():
                    offset = target - max(4, (canvas.winfo_height() - control.winfo_height()) // 2)
                    canvas.yview_moveto(max(0, offset) / scroll_height)
            self.after_idle(control.focus_set)

        self.after_idle(reveal)
        self.set_feedback("warning", message)

    def _build_action_buttons(self):
        self.upload_btn = ctk.CTkButton(self.buttons_frame, text="Upload Selected Movies",
                                        command=self._run_upload, height=40)
        self.upload_btn.grid(row=0, column=0, padx=(0, 5), pady=8, sticky="ew")
        self.stop_btn = ctk.CTkButton(
            self.buttons_frame, text="Stop Upload", command=self._stop_upload,
            state="disabled", fg_color=("#B0B0B0", "#555555"),
        )
        self.stop_btn.grid(row=0, column=1, padx=5, pady=8, sticky="ew")
        ctk.CTkButton(self.buttons_frame, text="Refresh Quota / Status",
                      command=self._load_status).grid(row=0, column=2, padx=5, pady=8, sticky="ew")
        ctk.CTkButton(self.buttons_frame, text="Clear Log", fg_color="transparent", border_width=1,
                      command=self.clear_log).grid(row=1, column=1, padx=5, pady=8, sticky="ew")
        self.reconcile_btn = ctk.CTkButton(self.buttons_frame, text="Check Earlier Upload",
                                           command=self._reconcile_earlier)
        self.reconcile_btn.grid(row=1, column=0, padx=5, pady=5, sticky="ew")
        self.next_btn = ctk.CTkButton(self.buttons_frame, text="Next: Manage Live",
                      command=self._open_next_step)
        self.next_btn.grid(row=2, column=0, columnspan=3, padx=5, pady=(0, 8), sticky="ew")

    def _stop_upload(self):
        """Request graceful stop between resumable chunks; no false claim of rollback."""
        if not self._running:
            return
        self._stop_event.set()
        self.stop_btn.configure(state="disabled", fg_color=("#B0B0B0", "#555555"))
        self.set_status("Stop requested. Waiting for the current step to finish…")
        self.log("An active YouTube request may finish. Reconcile any unconfirmed attempt before retrying.", "info")

    def _open_next_step(self):
        try:
            handoff_to_next(self, "view_edit_gui.py")
        except Exception as exc:
            messagebox.showerror("Next Step unavailable", str(exc))

    def _clear_selection(self):
        for var in self._checked.values():
            var.set(False)
        self._reset_approval()

    def _reset_approval(self):
        self._approval.set(False)

    def _show_all_movies(self):
        if not self._running:
            self._finished_folder = ""
            self._clear_selection()
            self._refresh_candidates()

    def _browse_finished_folder(self):
        if self._running:
            return
        from cot_gui.finished_movies import choose_finished_folder, open_finished_movies

        folder = choose_finished_folder(self, self._finished_folder or _config_value("OUTPUT_DIR"))
        if not folder:
            return
        self._finished_folder = folder
        self._clear_selection()
        self._refresh_candidates()
        open_finished_movies(self, folder=folder, csv_path=_config_value("CSV_PATH"),
                             get_upload_log=_upload_log, stage=self._stage_folder_movie,
                             on_change=self._refresh_candidates)

    def _stage_folder_movie(self, movie):
        if self._running:
            return False
        self._refresh_candidates()
        selected = next((var for path, var in self._checked.items()
                         if normal_path(path) == normal_path(movie)), None)
        if selected is None:
            messagebox.showwarning("Movie unavailable", "Refresh the folder and check the movie's metadata.",
                                   parent=self)
            return False
        self._clear_selection()
        selected.set(True)
        self.set_feedback("success", f"Staged {os.path.basename(movie)}. Review its upload settings.")
        return True

    def _in_finished_folder(self, movie):
        return not self._finished_folder or normal_path(os.path.dirname(movie)) == normal_path(self._finished_folder)

    def _open_local_metadata(self):
        """Return to metadata editor explicitly; uploading never guesses file links."""
        if any(var.get() for var in self._checked.values()) and not messagebox.askyesno(
                "Leave Upload?",
                "Opening Local Metadata closes this screen. Your checked movies, visibility and "
                "approval will be cleared (saved audience, disclosure and license choices are kept).\n\nContinue?",
                parent=self):
            return
        handoff_to_next(self, "metadata_gui.py",
                        project_path=os.environ.get("COT_PROJECT_PATH", ""),
                        movie_path=os.environ.get("COT_MOVIE_PATH", ""))

    def _link_saved_draft(self, item):
        """Recover one selected draft by explicitly choosing its finished MP4."""
        if self._running:
            return
        folder = item["folder"]
        source = self._source_for(item)
        start = next((v for v in (_config_value("OUTPUT_DIR"), source, os.path.expanduser("~"))
                      if v and os.path.isdir(v)), os.path.expanduser("~"))
        movie = filedialog.askopenfilename(parent=self, initialdir=start,
                   title="Choose FINISHED MP4 for saved draft: " + folder,
                   filetypes=[("MP4 movie", "*.mp4")])
        if not movie:
            self.set_status("No MP4 selected; metadata and uploads unchanged.")
            return
        try:
            from cot_gui.draft_review import open_draft_review
            self.set_status("Review and save the MP4 link for '" + folder + "'; nothing uploaded yet.")
            open_draft_review(self, movie=movie, source=source or None,
                target_folder=folder, target_movie_id=item.get("movie_id"), on_saved=self._after_draft_saved)
        except Exception as exc:
            self.set_feedback("error", "Could not open local draft: " + str(exc))
            self.log(str(exc), "error")

    def _after_draft_saved(self, movie, source):
        self._refresh_candidates()
        selected = os.path.normcase(os.path.abspath(movie)) if movie else ""
        if selected and any(os.path.normcase(os.path.abspath(item["movie"])) == selected
                            for item in self._items):
            self.set_feedback("success", "Local metadata saved — finished MP4 is READY for upload. Check its row, review settings, then press Upload Selected Movies.")
        else:
            self.set_feedback("warning", "Local metadata saved, but this MP4 is not in the ready list. Check the draft status and Upload Log before retrying.")

    def _source_for(self, item):
        known_source = str(item.get("row", {}).get("source_folder", "") or "").strip()
        if known_source and os.path.isdir(known_source):
            return known_source
        name = item["folder"]
        requested = os.environ.get("COT_PROJECT_PATH", "")
        if os.path.isdir(requested):
            if os.path.basename(os.path.normpath(requested)).casefold() == name.casefold():
                return requested
            subfolder = os.path.join(requested, name)
            if os.path.isdir(subfolder):
                return subfolder
        library = _config_value("PICTURES_DIR")
        candidate = os.path.join(library, name) if library else ""
        if candidate and os.path.isdir(candidate):
            return candidate
        parent = os.path.dirname(item["movie"])
        return parent if os.path.basename(parent).casefold() == name.casefold() else ""

    def _resolve_legacy(self, item):
        """User-directed reconciliation; legacy records are never guessed or deleted."""
        from cot_core.upload_identity import reconcile_legacy_history
        history_path = _config_value("UPLOAD_LOG") or os.path.join(_config_value("OUTPUT_DIR"), "upload_log.json")
        if not history_path or not os.path.isfile(history_path):
            self.set_feedback("error", "Legacy history file not found. Refresh upload status before continuing.")
            return
        is_same = messagebox.askyesnocancel(
            "Identify exact uploaded movie",
            "An old upload has this trip name, but its MP4 identity was never stored.\n\n"
            f"Current movie: {item['movie']}\n\n"
            "YES: This exact movie was already uploaded (link its old YouTube ID).\n"
            "NO: This is a DIFFERENT movie; it may be uploaded separately.\n"
            "CANCEL: Keep it blocked until you verify in YouTube Studio.", parent=self)
        if is_same is None:
            self.set_feedback("warning", "Legacy history unchanged. Verify the video in YouTube Studio first.")
            return
        if is_same is False and not messagebox.askyesno(
            "Confirm separate movie",
            "Have you checked YouTube Studio and confirmed this MP4 is NOT already uploaded?\n\n"
            "The application cannot establish this automatically from old history.\n"
            "Proceed ONLY if you are certain this is a distinct video.", parent=self):
            self.set_feedback("warning", "Legacy history unchanged; this movie remains blocked.")
            return
        try:
            reconcile_legacy_history(history_path, movie_id=item['movie_id'],
                movie_path=item['movie'], folder=item['folder'], same_uploaded_movie=bool(is_same))
            self._refresh_candidates()
            self.set_feedback("success", ("Linked this exact MP4 to its existing YouTube upload."
               if is_same else "Marked this exact MP4 as distinct from legacy history. It is eligible for review."))
        except Exception as exc:
            self.set_feedback("error", "Could not reconcile legacy upload history: " + str(exc))

    def _review_item(self, item):
        try:
            from cot_gui.draft_review import open_draft_review
            row = item["row"]
            open_draft_review(self, movie=item["movie"], source=row.get("source_folder") or None,
                              target_movie_id=item["movie_id"],
                              on_saved=lambda *_: self._refresh_candidates())
        except Exception as exc:
            messagebox.showerror("Cannot review metadata", str(exc))

    def _refresh_candidates(self):
        if self._running:
            return
        previously = {path for path, var in self._checked.items() if var.get()}
        for widget in self._movie_list.winfo_children():
            widget.destroy()
        self._checked = {}
        self._excluded_drafts = []
        try:
            csv_path = _config_value("CSV_PATH")
            self._items = [item for item in pending_items(csv_path, _upload_log())
                           if self._in_finished_folder(item["movie"])]
            preferred = os.environ.get("COT_MOVIE_PATH", "").strip() if not self._handoff_used else ""
            preferred = normal_path(preferred)
            try:
                choices = json.loads(os.environ.get("COT_UPLOAD_SELECTION", "[]")) if not self._handoff_used else []
                batch_preferred = {normal_path(p) for p in choices}
            except (ValueError, TypeError):
                batch_preferred = set()
            select_only_movie = (not self._handoff_used and not preferred and not batch_preferred
                                 and len(self._items) == 1)
            for index, item in enumerate(self._items):
                path = item["movie"]
                normalized = normal_path(path)
                selected = (select_only_movie or path in previously or normalized in batch_preferred
                            or (bool(preferred) and normalized == preferred))
                var = ctk.BooleanVar(value=selected)
                self._checked[path] = var
                item_row = ctk.CTkFrame(self._movie_list)
                item_row.grid(row=index, column=0, sticky="ew", padx=4, pady=3)
                item_row.grid_columnconfigure(0, weight=1)
                label = (f'{item["title"][:65]}  |  {os.path.basename(path)}'
                         f'  |  saved visibility: {item["privacy"]}')
                ctk.CTkCheckBox(item_row, text=label, variable=var,
                                command=self._reset_approval).grid(row=0, column=0, sticky="w", padx=6, pady=6)
                ctk.CTkLabel(item_row, text=path, anchor="w", justify="left",
                             wraplength=590).grid(row=1, column=0, sticky="ew", padx=6)
                ctk.CTkButton(item_row, text="Review / Edit", width=115,
                              command=lambda i=item: self._review_item(i)).grid(row=0, column=1, padx=6, pady=4)
            diagnostics = pending_diagnostics(csv_path, _upload_log())
            self._excluded_drafts = [x for x in draft_upload_statuses(csv_path, _upload_log())
                                     if not x["ready"] and self._in_finished_folder(x["movie"])]
            if self._excluded_drafts:
                offset = len(self._items)
                ctk.CTkLabel(self._movie_list,
                    text="SAVED DRAFTS NOT READY — resolve these before uploading",
                    anchor="w", font=ctk.CTkFont(weight="bold")).grid(
                       row=offset, column=0, sticky="ew", padx=6, pady=(14, 6))
                for j, draft in enumerate(self._excluded_drafts, start=offset+1):
                    recovery_row = ctk.CTkFrame(self._movie_list)
                    recovery_row.grid(row=j, column=0, sticky="ew", padx=4, pady=3)
                    recovery_row.grid_columnconfigure(0, weight=1)
                    ctk.CTkLabel(recovery_row, text=(draft["folder"] or "(unnamed trip)")
                        + "  —  " + draft["status"], wraplength=570,
                        justify="left", anchor="w").grid(row=0, column=0, sticky="ew", padx=8, pady=6)
                    if draft["status"].startswith("Legacy upload history"):
                        ctk.CTkButton(recovery_row, text="Resolve Legacy History", width=150,
                            command=lambda d=draft: self._resolve_legacy(d)).grid(
                                row=0, column=1, padx=6, pady=4)
                    elif draft["status"].startswith("Needs review"):
                        ctk.CTkButton(recovery_row, text="Review / Edit", width=135,
                            command=lambda d=draft: self._review_item(d)).grid(
                               row=0, column=1, padx=6, pady=4)
                    elif draft["folder"] and not draft["status"].startswith("Already uploaded"):
                        ctk.CTkButton(recovery_row, text="Choose MP4 / Edit", width=135,
                            command=lambda d=draft: self._link_saved_draft(d)).grid(
                               row=0, column=1, padx=6, pady=4)
            elif not self._items and self._finished_folder:
                ctk.CTkLabel(self._movie_list, text="No ready movies in the selected folder.",
                             anchor="w").grid(row=0, column=0, sticky="ew", padx=8, pady=12)
            elif not self._items:
                ctk.CTkLabel(self._movie_list,
                    text="No saved draft found. Start with Local Metadata, choose an existing MP4, "
                         "then save its title, description and tags.",
                    justify="left", anchor="w", wraplength=650).grid(
                        row=0, column=0, padx=8, pady=12, sticky="ew")
            self._count.set(
                f"{len(self._items)} READY to upload; {len(self._excluded_drafts)} saved draft(s) need attention. "
                + (pending_diagnostics_message(diagnostics) if not self._items else
                   "Only checked movies will be uploaded.")
                + (f"\nFolder: {self._finished_folder}" if self._finished_folder else ""))
            self._handoff_used = True
            self._reset_approval()
        except Exception as exc:
            self._items = []
            self._count.set("Cannot load pending movies: " + str(exc))
            self.log(f"Upload selection error: {exc}", "error")
        finally:
            self._queue_form_size()

    def _play_selected_movie(self):
        if self._running:
            return
        paths = [path for path, var in self._checked.items() if var.get()]
        if len(paths) != 1:
            messagebox.showinfo("Choose one movie", "Check exactly one movie to play, then press Play Selected Movie.", parent=self)
            return
        try:
            from cot_gui.draft_review import _play_movie
            _play_movie(paths[0])
        except Exception as exc:
            messagebox.showerror("Playback failed", str(exc), parent=self)

    def _selected(self):
        paths = [path for path, var in self._checked.items() if var.get()]
        visibility = self._privacy_var.get().strip().lower()
        # Validate the current CSV again just before upload, not only during screen load.
        csv_path = _config_value("CSV_PATH")
        items = pending_items(csv_path, _upload_log())
        validated_selection(items, paths, visibility)
        return paths, visibility

    def _upload_options(self):
        audience_choices = {"Yes — made for kids": "made_for_kids",
                            "No — not made for kids": "not_made_for_kids"}
        disclosure_choices = {"Yes — disclosure required": "yes",
                              "No — no realistic altered content": "no"}
        license_choices = {"Standard YouTube License": "youtube",
                           "Creative Commons — Attribution": "creativeCommon"}
        values = {
            "audience": audience_choices.get(self._audience_var.get()),
            "altered_content": disclosure_choices.get(self._altered_var.get()),
            "license": license_choices.get(self._license_var.get()),
            "paid_promotion": ("yes" if self._paid_var.get().startswith("Yes") else "no"),
            "embeddable": self._embedding_var.get(),
            "public_stats": self._stats_var.get(),
        }
        validate_upload_options(values)
        return values

    def _set_worker_controls(self, active):
        self._running = active
        state = "disabled" if active else "normal"
        for button in (self.upload_btn, self.next_btn, self.back_btn, self.reconcile_btn):
            button.configure(state=state)
        self.stop_btn.configure(state="normal" if active else "disabled",
                                fg_color="#B91C1C" if active else ("#B0B0B0", "#555555"))
        if active:
            self.show_progress()
        else:
            self.hide_progress()

    def _background(self, worker, complete):
        """Return results to Tk through a queue, never by calling Tk from a worker."""
        def run():
            try:
                result = worker()
                self._worker_events.put(("done", (result, None)))
            except Exception as exc:
                self._worker_events.put(("done", (None, exc)))
        def poll():
            try:
                while True:
                    event, value = self._worker_events.get_nowait()
                    if event == "done":
                        try:
                            complete(*value)
                        except Exception as exc:
                            self._set_worker_controls(False)
                            self.set_feedback("error", "Upload screen error: " + (str(exc) or type(exc).__name__))
                            self.log("UPLOAD SCREEN ERROR: " + (str(exc) or type(exc).__name__), "error")
                        return
                    if not self._stop_event.is_set():
                        self.set_status(value)
            except queue.Empty:
                self.after(75, poll)
        threading.Thread(target=run, daemon=True).start()
        self.after(75, poll)

    def _run_upload(self):
        if self._running:
            return
        try:
            paths, visibility = self._selected()
        except (ValueError, OSError, RuntimeError) as exc:
            messagebox.showerror("Upload selection", str(exc), parent=self)
            return
        missing = ((self._audience_var, "Choose audience", "audience", "choose whether the movie is made for kids."),
                   (self._altered_var, "Choose disclosure", "altered_content", "choose whether the movie contains realistic altered content."),
                   (self._license_var, "Choose license", "license", "choose a YouTube license."))
        for variable, placeholder, field, instruction in missing:
            if variable.get() == placeholder:
                self._show_upload_field(self._declaration_controls[field], f"In YouTube upload settings, {instruction}")
                return
        try:
            options = self._upload_options()
        except ValueError as exc:
            self.set_feedback("warning", str(exc))
            return
        if not self._approval.get():
            self._show_upload_field(self._approval_box, "Review the selected movies and upload settings, then check the approval box.")
            return
        _save_declaration_defaults({"audience": self._audience_var.get(),
                                    "altered_content": self._altered_var.get(),
                                    "license": self._license_var.get()})
        dry = self._dryrun_var.get()
        rows = {normal_path(item["movie"]): item["row"].copy() for item in self._items}
        self._stop_event.clear()
        self.clear_log()
        self._set_worker_controls(True)
        self.set_status("Checking the selected files and saved metadata…"
                        if dry else "Checking your YouTube channel, selected files and saved metadata…")

        def prepare():
            from youtube_upload import prepare_upload_review
            return prepare_upload_review(
                dry_run=dry, selected_movies=paths, privacy_override=visibility, upload_options=options,
                shown_rows=rows, cancel_event=self._stop_event)

        def prepared(payload, error):
            self._set_worker_controls(False)
            if self._stop_event.is_set():
                self.set_feedback("info", "Review stopped. Nothing uploaded.")
                return
            if error:
                self._reset_approval()
                self._finish(error=error)
                return
            review, service = payload
            if dry:
                from cot_core.upload_review import format_review
                self.log(format_review(review), "info")
                self._finish({"dry_run": True, "previewed": len(review.movies)})
                return
            if not self._confirm_review(review):
                self._reset_approval()
                self.set_feedback("info", "Review canceled. Nothing uploaded.")
                return
            # Controls remain addressable while preparing. Recheck the chosen state before sending.
            try:
                if (not self._approval.get() or self._selected() != (paths, visibility)
                        or self._upload_options() != options or self._dryrun_var.get()):
                    raise ValueError("The selection or declarations changed. Review the uploads again.")
            except (ValueError, OSError, RuntimeError) as exc:
                self._reset_approval()
                messagebox.showerror("Upload selection changed", str(exc), parent=self)
                return
            self._set_worker_controls(True)
            self.set_status("Validating approval before uploading…")
            self._background(lambda: self._upload_thread(review, service), self._finish)

        self._background(prepare, prepared)

    def _confirm_review(self, review):
        from cot_core.upload_review import format_review
        dialog = ctk.CTkToplevel(self)
        dialog.title("Review Exact YouTube Uploads")
        dialog.transient(self)
        width, _ = fit_dialog_to_screen(dialog, width=820, height=620, min_width=380, min_height=320)
        dialog.grid_columnconfigure(0, weight=1)
        dialog.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(dialog, text="Verify the channel and every movie before approving.",
                     anchor="w", wraplength=max(260, width - 40)).grid(row=0, column=0, sticky="ew", padx=12, pady=8)
        review_text = ctk.CTkTextbox(dialog, wrap="word")
        review_text.grid(row=1, column=0, sticky="nsew", padx=12)
        review_text.insert("1.0", format_review(review))
        review_text.configure(state="disabled")
        actions = ctk.CTkFrame(dialog)
        actions.grid(row=2, column=0, sticky="ew", padx=12, pady=10)
        confirmed = False
        def approve():
            nonlocal confirmed
            confirmed = True
            dialog.destroy()
        cancel = ctk.CTkButton(actions, text="Cancel", command=dialog.destroy)
        cancel.pack(side="right", padx=6, pady=6)
        ctk.CTkButton(actions, text="Approve Exact Uploads", command=approve).pack(side="right", padx=6, pady=6)
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        # CTkToplevel can open behind the main window, leaving the upload looking stalled.
        bring_dialog_to_front(dialog, self)
        dialog.wait_visibility()
        dialog.grab_set()
        bring_dialog_to_front(dialog, self)
        cancel.focus_set()
        self.wait_window(dialog)
        return confirmed

    def _upload_thread(self, review, service):
        from cot_core.upload_core import run_uploads

        return run_uploads(reload_module=False, approved_review=review, service=service,
                           cancel_event=self._stop_event,
                           progress=lambda text: self._worker_events.put(("progress", text)))

    def _reconcile_earlier(self):
        if self._running:
            return
        try:
            from youtube_upload import list_upload_reconciliations, reconcile_upload
            entries = list_upload_reconciliations()
        except Exception as exc:
            messagebox.showerror("Cannot open upload journal", str(exc), parent=self)
            return
        if not entries:
            messagebox.showinfo("Upload reconciliation", "There are no unresolved upload attempts.", parent=self)
            return
        decision = self._choose_upload_recovery(entries)
        if decision is None:
            return
        entry, receipt = decision
        no_upload = receipt is None
        self._stop_event.clear()
        self._set_worker_controls(True)
        self.set_status("Reconciling the selected upload attempt…")
        def complete(_result, error):
            self._set_worker_controls(False)
            if error:
                self.set_feedback("error", "Reconciliation stopped: " + (str(error) or type(error).__name__))
            else:
                self.set_feedback("success", "You can review and upload this movie again." if no_upload
                                  else "Video verified and recorded as uploaded.")
            self._refresh_candidates()
        self._background(lambda: reconcile_upload(
            entry["attempt"], youtube_id=receipt,
            confirmed_absent=no_upload, cancel_event=self._stop_event), complete)

    def _choose_upload_recovery(self, entries):
        dialog = ctk.CTkToplevel(self)
        dialog.title("Check an earlier YouTube upload")
        dialog.transient(self)
        width, _ = fit_dialog_to_screen(dialog, width=660, height=540, min_width=360, min_height=330)
        dialog.grid_columnconfigure(0, weight=1)
        dialog.grid_rowconfigure(0, weight=1)
        body = ctk.CTkScrollableFrame(dialog)
        body.grid(row=0, column=0, sticky="nsew", padx=14, pady=(14, 4))
        body.grid_columnconfigure(0, weight=1)
        text_font = ctk.CTkFont(size=16)
        heading_font = ctk.CTkFont(size=19, weight="bold")
        labels = []

        def label(parent, text, font=text_font):
            widget = ctk.CTkLabel(parent, text=text, font=font, anchor="w", justify="left")
            widget.pack(fill="x", padx=12, pady=(3, 5))
            labels.append(widget)
            return widget

        def wrap_labels(logical_width):
            for widget in labels:
                widget.configure(wraplength=max(180, logical_width - 90))

        intro = ctk.CTkFrame(body, fg_color="transparent")
        intro.pack(fill="x")
        label(intro, "Is this movie in YouTube Studio?", heading_font)
        label(intro, "Open YouTube Studio → Content and check the channel shown below."
              + (" Select the attempt you checked." if len(entries) > 1 else ""))
        selected = ctk.StringVar(master=dialog)
        result = None

        def choose(entry, receipt):
            nonlocal result
            result = (entry, receipt)
            dialog.destroy()

        for entry in entries:
            card = ctk.CTkFrame(body)
            card.pack(fill="x", padx=4, pady=5)
            if len(entries) > 1:
                ctk.CTkRadioButton(card, text=f"Attempt {entry['attempt']}", font=text_font,
                                   variable=selected, value=entry["attempt"]).pack(anchor="w", padx=12, pady=6)
            label(card, entry["title"], heading_font)
            label(card, f"{entry['movie_path']}\nChannel ID {entry['channel']}\n"
                  f"Attempt date (UTC) {entry['created'][:16].replace('T', ' ')}")

        actions = ctk.CTkFrame(body, fg_color="transparent")
        actions.pack(fill="x", pady=4)
        explanation = label(actions, "")
        video_id = ctk.CTkEntry(actions, font=text_font, height=36, placeholder_text="YouTube video ID")
        validation = ctk.CTkLabel(actions, text="", font=text_font, anchor="w", justify="left")
        labels.append(validation)

        def verify():
            receipt = video_id.get().strip()
            if re.fullmatch(r"[A-Za-z0-9_-]{11}", receipt):
                choose(current_entry(), receipt)
            else:
                validation.configure(text="Enter the 11-character video ID from YouTube Studio.")
                video_id.focus_set()

        verify_button = ctk.CTkButton(actions, text="Verify and record video", font=text_font,
                                      height=36, command=verify)

        def show_receipt():
            video_id.delete(0, "end")
            video_id.insert(0, current_entry()["youtube_id"] or "")
            video_id.pack(fill="x", padx=12, pady=4)
            validation.pack(fill="x", padx=12)
            verify_button.pack(anchor="w", padx=12, pady=4)
            video_id.focus_set()

        def current_entry():
            return next((entry for entry in entries if entry["attempt"] == selected.get()), None)

        absent = ctk.CTkButton(actions, text="Video is missing — allow retry", font=text_font, height=36,
                              command=lambda: choose(current_entry(), None))
        absent.pack(fill="x", padx=12, pady=4)
        found = ctk.CTkButton(actions, text="I found the video", font=text_font, height=36,
                             command=show_receipt)
        found.pack(fill="x", padx=12, pady=4)

        def update_choice(*_args):
            entry = current_entry()
            can_retry = entry is not None and not entry["youtube_id"]
            absent.configure(state="normal" if can_retry else "disabled")
            found.configure(state="normal" if entry else "disabled")
            if entry is None:
                explanation.configure(text="Select a movie to continue.")
            elif can_retry:
                explanation.configure(text="If the movie is missing, you can allow a retry. "
                                           "You’ll still review and approve any new upload.")
            else:
                explanation.configure(text="YouTube already returned a video ID. Verify that video in Studio.")
            video_id.pack_forget()
            validation.pack_forget()
            validation.configure(text="")
            verify_button.pack_forget()

        video_id.bind("<Return>", lambda _: verify())
        selected.trace_add("write", update_choice)
        if len(entries) == 1:
            selected.set(entries[0]["attempt"])
        else:
            update_choice()
        wrap_labels(width)
        dialog.bind("<Configure>", lambda event: wrap_labels(dialog._reverse_window_scaling(event.width))
                    if event.widget is dialog else None)
        cancel = ctk.CTkButton(dialog, text="Cancel", font=text_font, height=36, command=dialog.destroy)
        cancel.grid(row=1, column=0, sticky="e", padx=14, pady=(4, 12))
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        bring_dialog_to_front(dialog, self)
        dialog.wait_visibility()
        dialog.grab_set()
        bring_dialog_to_front(dialog, self)
        cancel.focus_set()
        self.wait_window(dialog)
        return result

    def _finish(self, result=None, error=None):
        self._set_worker_controls(False)
        quota_message = None
        if error:
            self.set_feedback("error", "Upload failed — no success confirmed; see log for details")
            self.log("UPLOAD ERROR: " + (str(error) or type(error).__name__), "error")
            if is_quota_error(error):
                quota_message = ("YouTube reported that a daily quota or upload limit has been reached. "
                                 "No upload was confirmed. Try again later.")
        elif not isinstance(result, dict):
            self.set_feedback("warning", "Upload outcome unconfirmed — check YouTube Studio before retrying")
            self.log("Uploader did not return a verifiable result", "error")
        elif result.get("dry_run"):
            count = result.get("previewed", 0)
            self.set_feedback("success", f"Dry run complete: {count} movie(s) previewed; none uploaded")
        else:
            uploaded = result.get("uploaded", [])
            failed = result.get("failed", [])
            lines = [f"Uploaded {len(uploaded)} of {result.get('total_selected', len(uploaded))} selected movie(s)."]
            lines.extend(f"{item['title']}: {item['url']}" for item in uploaded)
            if failed:
                lines.append(f"\n{len(failed)} failed or unconfirmed:")
                lines.extend(f"{item['folder']}: {item['reason']}" for item in failed)
            lines.extend(result.get("warnings", []))
            if result.get("quota_stopped"):
                if result.get("quota_source") == "youtube":
                    quota_message = ("YouTube reported that a daily quota or upload limit has been reached. "
                                     "The upload session has stopped. Try again later.")
                else:
                    quota_message = ("The toolkit's estimated daily API quota and safety buffer do not allow "
                                     "another upload. This is an estimate, not a confirmation from YouTube.")
                quota_message += f"\n\n{len(uploaded)} of {result.get('total_selected', len(uploaded))} selected movie(s) confirmed uploaded."
                if failed:
                    quota_message += ("\n\nAn upload may be unconfirmed. Use Check Earlier Upload and check "
                                      "YouTube Studio before retrying.")
                if result.get("warnings"):
                    quota_message += "\n\nCheck the upload log for warnings, including any unconfirmed thumbnail."
                lines.append(quota_message)
            if result.get("stopped"):
                lines.append("Stopped at user request. Check YouTube Studio before retrying unconfirmed uploads.")
            detail = "\n".join(lines)
            self.log(detail, "success" if uploaded and not failed else "error")
            complete = bool(uploaded) and not failed and not result.get("quota_stopped") and not result.get("stopped")
            self.set_feedback("success" if complete else "warning",
                f"Upload {'complete' if complete else 'incomplete'}: {len(uploaded)} confirmed, "
                f"{len(failed)} failed/unconfirmed. See log for individual results.")
        self._refresh_candidates()
        if quota_message:
            self.set_feedback("warning", "Upload stopped: quota estimate or YouTube limit; see log for details")
            quota_message += ("\n\nYouTube API quota normally resets at midnight Pacific time; "
                              "channel upload limits may differ.")
            messagebox.showwarning("YouTube upload quota warning", quota_message, parent=self)

    def _load_status(self):
        if self._running:
            return
        self._set_worker_controls(True)
        self.stop_btn.configure(state="disabled")
        self.set_status("Loading local upload status and quota…")

        def execute():
            from contextlib import redirect_stdout
            from cot_core.upload_core import show_status, show_quota_status
            output = io.StringIO()
            with redirect_stdout(output):
                show_status(reload_module=False)
                show_quota_status(reload_module=False)
            return output.getvalue()

        def complete(output, error):
            self._set_worker_controls(False)
            if error:
                self.log("Could not load upload status: " + (str(error) or type(error).__name__), "error")
            elif output:
                self.log(output, "info")
            self.set_status("Upload status unavailable: " + (str(error) or type(error).__name__)
                            if error else "Upload status loaded")

        self._background(execute, complete)


if __name__ == "__main__":
    try:
        install_global_crash_handler(tool="upload_gui", out_dir=SCRIPTS_DIR,
                                     log_path=os.path.join(SCRIPTS_DIR, "launcher_log.txt"))
    except Exception:
        pass
    app = UploadGui()
    app.mainloop()
