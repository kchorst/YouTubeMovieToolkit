import os
import sys
import threading
import webbrowser
from typing import Dict, List, Optional, Tuple

SCRIPTS_DIR = os.environ.get(
    "COT_SCRIPTS_DIR",
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
sys.path.insert(0, SCRIPTS_DIR)

import customtkinter as ctk
from tkinter import filedialog, messagebox, simpledialog

from cot_gui.cot_base_gui import CotBaseWindow
from cot_core.crash_utils import install_global_crash_handler
from cot_core.playlist_identity import playlist_choice_labels
from cot_core.playlist_membership import (MultiPlaylistReport, MutationReport, PlaylistVideo, manage_videos,
                                          parse_video_id, playlist_videos, rename_playlist)
from cot_core.last_run_utils import LastRunArtifact
from cot_core.run_utils import run_with_artifact
from cot_core.settings_store import settings_dir
from cot_core.window_geometry import fit_dialog_to_screen
from cot_core.youtube_requests import RequestBudget, mutation_may_have_succeeded

from cot_core.playlist_core import (
    ChannelVideo,
    Suggestion,
    load_queue_csv,
    suggest_from_channel,
    suggest_from_queue_csv,
)


class PlaylistManagerGui(CotBaseWindow):
    def __init__(self):
        super().__init__(
            title="Playlist Manager",
            subtitle="All videos | Manage playlists | Add membership without moving videos",
            width=1160, height=750, scroll_options=False,
        )
        self._youtube = None
        self._auth_lock = threading.Lock()
        self._playlists = []
        self._uploads = []
        self._queue_rows = []
        self._queue_fields = []
        self._selected_playlist_id = None
        self._playlist_labels = {}
        self._scan_cancel = threading.Event()
        self._scan_running = False
        self._mutation_running = False
        self._browse_serial = 0
        self._browse_loading = False
        self._browse_mode = ""
        self._viewed_playlist_id = ""
        self._browse_videos = []
        self._browse_checks = []
        self._member_selection = set()
        self._library_videos = []
        self._library_selection = set()
        self._destination_selection = set()
        self._library_loaded = False
        self._membership_index = {}
        self._membership_errors = {}
        self._membership_loaded = False
        self._membership_serial = 0
        self._preserve_action_feedback = False
        self._membership_cancel = threading.Event()
        self._ui_mode = "videos"
        self._create_select_id = ""
        self._created_name = ""
        self._refresh_after_action = None
        self._feedback_details = []
        self._playlist_refresh_serial = 0
        self._playlist_refresh_cancel = threading.Event()
        self._playlist_next_notice = None
        self._scan_limit_var = ctk.StringVar(value="500")
        self._expand_var = ctk.BooleanVar(value=False)
        self._queue_csv_var = ctk.StringVar(value="")
        self._queue_title_field_var = ctk.StringVar(value="")
        self._checks = []
        self._suggest_dialog = None
        self.grid_rowconfigure(1, weight=1)
        self.grid_rowconfigure(3, weight=0, minsize=0)
        self.options_frame.grid_configure(sticky="nsew", padx=8, pady=(5, 0))
        self._log_box.master.grid_remove()
        self._build_options()
        self._build_action_buttons()
        self._build_membership_controls()
        self._build_library_controls()
        self._show_mode("videos", fetch=False)
        self.after(200, self._load_playlists_async)
        self.after(350, self._browse_channel_async)

    def _can_navigate(self):
        if self._scan_running or self._mutation_running:
            messagebox.showwarning("Playlist operation running",
                "Wait for the current operation to finish. For scans, press Stop Scan first.", parent=self)
            return False
        self._playlist_refresh_cancel.set()
        self._membership_cancel.set()
        return super()._can_navigate()

    def _build_options(self):
        area = self.options_frame
        area.grid_columnconfigure(0, weight=1)
        area.grid_rowconfigure(1, weight=1)
        modebar = ctk.CTkFrame(area, fg_color="transparent")
        modebar.grid(row=0, column=0, sticky="ew", padx=5, pady=(3, 1))
        modebar.grid_columnconfigure((0, 1), weight=1)
        self._videos_mode_btn = ctk.CTkButton(modebar, text="1. All Videos — assign to playlists",
            height=33, command=lambda: self._show_mode("videos"))
        self._videos_mode_btn.grid(row=0, column=0, sticky="ew", padx=4)
        self._playlists_mode_btn = ctk.CTkButton(modebar, text="2. Manage Playlists — view members",
            height=33, command=lambda: self._show_mode("playlists"))
        self._playlists_mode_btn.grid(row=0, column=1, sticky="ew", padx=4)

        self._library_page = ctk.CTkFrame(area, fg_color="transparent")
        self._library_page.grid(row=1, column=0, sticky="nsew", padx=4, pady=(2, 0))
        self._library_page.grid_columnconfigure(0, weight=3, minsize=340)
        self._library_page.grid_columnconfigure(1, weight=2, minsize=210)
        self._library_page.grid_rowconfigure(0, weight=1)
        self._library_left = ctk.CTkFrame(self._library_page)
        self._library_left.grid(row=0, column=0, sticky="nsew", padx=(0, 4))
        self._library_left.grid_columnconfigure(0, weight=1)
        self._library_left.grid_rowconfigure(3, weight=1)
        self._library_right = ctk.CTkFrame(self._library_page)
        self._library_right.grid(row=0, column=1, sticky="nsew", padx=(4, 0))
        self._library_right.grid_columnconfigure(0, weight=1)
        self._library_right.grid_rowconfigure(2, weight=1)

        self._manage_page = ctk.CTkFrame(area, fg_color="transparent")
        self._manage_page.grid(row=1, column=0, sticky="nsew", padx=4, pady=(2, 0))
        self._manage_page.grid_columnconfigure(0, weight=2, minsize=220)
        self._manage_page.grid_columnconfigure(1, weight=3, minsize=340)
        self._manage_page.grid_rowconfigure(0, weight=1)
        self._left = ctk.CTkFrame(self._manage_page)
        self._left.grid(row=0, column=0, sticky="nsew", padx=(0, 4))
        self._left.grid_columnconfigure(0, weight=1)
        self._left.grid_rowconfigure(3, weight=1)
        self._right = ctk.CTkFrame(self._manage_page)
        self._right.grid(row=0, column=1, sticky="nsew", padx=(4, 0))
        self._right.grid_columnconfigure(0, weight=1)
        self._right.grid_rowconfigure(3, weight=1)

        ctk.CTkLabel(self._left, text="YOUR PLAYLISTS", anchor="w",
            font=ctk.CTkFont(size=14, weight="bold")).grid(
            row=0, column=0, sticky="ew", padx=10, pady=(8, 3))
        ctk.CTkButton(self._left, text="Refresh Playlists", command=self._load_playlists_async,
            height=28).grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 3))
        self._playlist_filter_var = ctk.StringVar(value="")
        ctk.CTkEntry(self._left, textvariable=self._playlist_filter_var,
            placeholder_text="Search playlists", height=28).grid(row=2, column=0, sticky="ew", padx=8, pady=3)
        self._playlist_filter_var.trace_add("write", lambda *_: self._render_playlist_choices())
        self._playlist_scroll = ctk.CTkScrollableFrame(self._left, label_text="Select a playlist")
        self._playlist_scroll.grid(row=3, column=0, sticky="nsew", padx=6, pady=(3, 5))
        self._playlist_scroll.grid_columnconfigure(0, weight=1)
        self._playlist_var = ctk.StringVar(value="")
        self._playlist_menu = ctk.CTkOptionMenu(self._left, values=[""],
            variable=self._playlist_var, command=self._on_select_playlist)
        # Accessible alternative to clicking a long, scrollable playlist list.
        self._playlist_menu.grid(row=4, column=0, sticky="ew", padx=8, pady=(1, 4))
        self._new_title_var = ctk.StringVar(value="")
        self._new_visibility_var = ctk.StringVar(value="private")
        self._rename_btn = ctk.CTkButton(self._left, text="Rename Selected Playlist",
            command=self._rename_playlist_async, state="disabled", height=28)
        self._rename_btn.grid(row=5, column=0, sticky="ew", padx=8, pady=(0, 4))
        self._build_create_playlist(self._left, row=6)

        fb = ctk.CTkFrame(area, corner_radius=7)
        fb.grid(row=2, column=0, sticky="ew", padx=8, pady=(4, 3))
        fb.grid_columnconfigure(0, weight=1)
        self._feedback_var = ctk.StringVar(value="Ready — choose All Videos or Manage Playlists.")
        self._feedback_label = ctk.CTkLabel(fb, textvariable=self._feedback_var,
            justify="left", anchor="w", height=30, wraplength=1040)
        self._feedback_label.grid(row=0, column=0, sticky="ew", padx=9, pady=1)
        self._details_btn = ctk.CTkButton(fb, text="Show Details", width=105, height=27,
            command=self._show_feedback_details, state="disabled")
        self._details_btn.grid(row=0, column=1, padx=5)
        self._feedback_details_box = ctk.CTkTextbox(fb, height=96, wrap="word")
        self._feedback_details_box.grid(row=1, column=0, columnspan=2,
            sticky="ew", padx=8, pady=(2, 7))
        self._feedback_details_box.grid_remove()
        self._feedback_details_open = False

    def _build_action_buttons(self):
        self.buttons_frame.grid_columnconfigure((0, 1, 2), weight=1)
        self.suggest_btn = ctk.CTkButton(self.buttons_frame, text="Advanced Suggestions",
            command=self._open_suggestions, height=32)
        self.suggest_btn.grid(row=0, column=0, sticky="ew", padx=4, pady=2)
        ctk.CTkButton(self.buttons_frame, text="Refresh Current List",
            command=self._refresh_current, height=32).grid(
            row=0, column=1, sticky="ew", padx=4, pady=2)
        self.stop_btn = ctk.CTkButton(self.buttons_frame, text="Stop Scan / Action",
            command=self._stop_scan, state="disabled", fg_color="#565656", height=32)
        self.stop_btn.grid(row=0, column=2, sticky="ew", padx=4, pady=2)

    def _open_suggestions(self):
        """Keep optional advanced scans accessible without hiding playlist members."""
        if self._suggest_dialog is not None and self._suggest_dialog.winfo_exists():
            self._suggest_dialog.lift()
            self._suggest_dialog.focus_set()
            return
        dialog = ctk.CTkToplevel(self)
        self._suggest_dialog = dialog
        dialog.title("Advanced Playlist Suggestions")
        dialog.transient(self)
        fit_dialog_to_screen(dialog, width=780, height=560)

        def close_suggestions():
            dialog.destroy()
            self._suggest_dialog = None
            focus = self.suggest_btn if self._ui_mode == "playlists" else self._playlists_mode_btn
            focus.focus_set()

        dialog.protocol("WM_DELETE_WINDOW", close_suggestions)
        dialog.bind("<Escape>", lambda _event: close_suggestions())
        dialog.lift()
        dialog.after_idle(dialog.focus_set)
        dialog.grid_columnconfigure(0, weight=1)
        dialog.grid_rowconfigure(3, weight=1)
        controls = ctk.CTkFrame(dialog)
        controls.grid(row=0, column=0, sticky="ew", padx=12, pady=8)
        ctk.CTkLabel(controls, text="Channel scan limit").pack(side="left", padx=5)
        ctk.CTkOptionMenu(controls, values=["200", "500", "1000"],
            variable=self._scan_limit_var, width=100).pack(side="left", padx=5)
        ctk.CTkCheckBox(controls, text="Fetch all pages", variable=self._expand_var).pack(side="left", padx=5)
        csv_row = ctk.CTkFrame(dialog)
        csv_row.grid(row=1, column=0, sticky="ew", padx=12, pady=3)
        csv_row.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(csv_row, text="Optional upload CSV").grid(row=0, column=0, padx=6)
        ctk.CTkEntry(csv_row, textvariable=self._queue_csv_var).grid(row=0, column=1, sticky="ew", padx=5)
        ctk.CTkButton(csv_row, text="Browse", width=90, command=self._browse_queue_csv).grid(row=0, column=2, padx=5)
        self._queue_title_field_menu = ctk.CTkOptionMenu(csv_row, values=[""],
            variable=self._queue_title_field_var, width=170)
        self._queue_title_field_menu.grid(row=1, column=1, sticky="w", padx=5, pady=5)
        actions = ctk.CTkFrame(dialog, fg_color="transparent")
        actions.grid(row=2, column=0, sticky="ew", padx=12, pady=3)
        ctk.CTkButton(actions, text="Scan Suggestions", command=self._suggest_async).pack(side="left", padx=5)
        self.add_selected_btn = ctk.CTkButton(actions, text="Add Selected (Uploaded)",
            command=self._add_selected_async)
        self.add_selected_btn.pack(side="left", padx=5)
        ctk.CTkButton(actions, text="Close", command=close_suggestions).pack(side="right", padx=5)
        self._list_frame = ctk.CTkFrame(dialog)
        self._list_frame.grid(row=3, column=0, sticky="nsew", padx=12, pady=(3, 10))
        self._list_frame.grid_rowconfigure(1, weight=1)
        self._list_frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(self._list_frame, text="Suggested videos (check to add to selected playlist)",
            anchor="w").grid(row=0, column=0, sticky="ew", padx=6, pady=5)
        self._scroll = ctk.CTkScrollableFrame(self._list_frame)
        self._scroll.grid(row=1, column=0, sticky="nsew", padx=6, pady=6)
        self._checks = []

    def _browse_queue_csv(self):
        path = filedialog.askopenfilename(
            title="Select CSV",
            filetypes=[("CSV", "*.csv"), ("All files", "*.*")],
        )
        if not path:
            return
        self._queue_csv_var.set(path)
        self._load_queue_csv(path)

    def _load_queue_csv(self, path: str):
        rows, fields = load_queue_csv(path)
        self._queue_rows = rows
        self._queue_fields = fields
        values = fields if fields else [""]
        try:
            self._queue_title_field_menu.configure(values=values)
        except Exception:
            pass
        # heuristic default
        for candidate in ("title", "video_title", "Title", "youtube_title"):
            if candidate in fields:
                self._queue_title_field_var.set(candidate)
                break
        if not self._queue_title_field_var.get() and values:
            self._queue_title_field_var.set(values[0])

    def _ensure_youtube(self, budget=None):
        if self._youtube is not None:
            return self._youtube
        budget = budget or RequestBudget.start(120)
        from youtube_upload import authenticate
        # Each worker owns its own non-thread-safe Google HTTP client.
        while not self._auth_lock.acquire(timeout=min(.1, budget.remaining())):
            pass
        try:
            budget.check()
            return authenticate(cancel_event=budget.cancel_event, deadline=budget.deadline)
        finally:
            self._auth_lock.release()

    def _load_playlists_async(self):
        if self._mutation_running:
            return
        self._playlist_refresh_cancel.set()
        self._playlist_refresh_cancel = threading.Event()
        self._playlist_refresh_serial += 1
        serial = self._playlist_refresh_serial
        self._notify("running", "Loading your YouTube playlists…")
        threading.Thread(target=self._load_playlists_thread,
            args=(serial, self._playlist_refresh_cancel), daemon=True).start()

    def _load_playlists_thread(self, serial=None, cancel=None):
        try:
            budget = RequestBudget.start(180, cancel)
            yt = self._ensure_youtube(budget)
            playlists = []
            token = None
            seen_tokens = set()
            while True:
                result = budget.read(yt.playlists().list(part="snippet,contentDetails", mine=True,
                    maxResults=50, pageToken=token), attempts=3)
                for row in result.get("items") or []:
                    pid = row.get("id")
                    if pid:
                        playlists.append({"id":pid, "title":(row.get("snippet") or {}).get("title") or pid})
                token = result.get("nextPageToken")
                if not token:
                    break
                if token in seen_tokens:
                    raise RuntimeError("YouTube repeated a playlist page token. Refresh to try again.")
                seen_tokens.add(token)
            def apply():
                if serial is not None and serial != self._playlist_refresh_serial:
                    return
                self._playlists = playlists
                valid = {p["id"] for p in playlists}
                if self._selected_playlist_id not in valid:
                    self._selected_playlist_id = None
                self._rename_btn.configure(state="normal" if self._selected_playlist_id else "disabled")
                created = self._create_select_id in valid
                if created:
                    self._selected_playlist_id = self._create_select_id
                    self._destination_selection = {self._create_select_id}
                    self._library_selection.clear()
                    self._create_select_id = ""
                    self._new_title_var.set("")
                self._update_playlist_choices(playlists)
                # Playlist creation/removal changes the membership scope.
                if self._library_loaded:
                    self._refresh_memberships_async()
                if created and self._ui_mode == "playlists":
                    self._refresh_after_action = ("success",
                        f"Created playlist '{self._created_name}'. You can now add videos from All Videos.", [])
                if self._selected_playlist_id:
                    label = next((k for k,v in self._playlist_labels.items()
                                  if v == self._selected_playlist_id), "")
                    self._playlist_var.set(label)
                    if self._ui_mode == "playlists":
                        self._start_browse("playlist", self._selected_playlist_id)
                else:
                    self._playlist_var.set("")
                    self._browse_videos = []
                    self._render_members()
                    self._browse_status.set("Select a playlist on the left to view its videos.")
                if self._playlist_next_notice:
                    self._notify(*self._playlist_next_notice)
                    self._playlist_next_notice = None
                elif created:
                    self._notify("success", f"Created playlist '{self._created_name}'. "
                        "Select channel videos to add; existing memberships stay intact.")
                    self._created_name = ""
                else:
                    self._notify("success", f"Loaded {len(playlists)} playlists. "
                        "Choose a playlist to see its members.")
            self.post_ui(apply)
        except InterruptedError:
            return
        except Exception as exc:
            def failed(reason):
                if serial is None or serial == self._playlist_refresh_serial:
                    if self._playlist_next_notice:
                        kind, notice = self._playlist_next_notice
                        self._notify("warning", f"{notice} Playlist refresh failed: {reason}")
                        self._playlist_next_notice = None
                    else:
                        self._notify("error", f"Playlist refresh failed: {reason}")
            self.post_ui(failed, str(exc))

    def _render_playlist_choices(self):
        if not hasattr(self, "_playlist_scroll"):
            return
        for widget in self._playlist_scroll.winfo_children():
            widget.destroy()
        query = self._playlist_filter_var.get().strip().casefold()
        from collections import Counter
        counts = Counter(p.get("title", "Untitled") for p in self._playlists)
        for i, playlist in enumerate(p for p in self._playlists
                                     if query in p.get("title", "").casefold()):
            selected = playlist["id"] == self._selected_playlist_id
            title = playlist.get("title", "Untitled")
            visible_title = f"{title}  [{playlist['id'][-6:]}]" if counts[title] > 1 else title
            ctk.CTkButton(self._playlist_scroll,
                text=visible_title, anchor="w", height=33,
                fg_color="#246B9C" if selected else "transparent", border_width=1,
                command=lambda p=playlist["id"]: self._choose_playlist_id(p)).grid(
                row=i, column=0, sticky="ew", padx=4, pady=2)

    def _choose_playlist_id(self, pid: str):
        if self._mutation_running or (self._scan_running and not self._browse_loading):
            self._notify("warning", "An operation is running; finish or stop before changing playlist.")
            return
        if pid not in {p["id"] for p in self._playlists}:
            self._notify("error", "Playlist no longer available; refresh the list.")
            return
        self._selected_playlist_id = pid
        self._rename_btn.configure(state="normal")
        self._playlist_var.set(next((k for k,v in self._playlist_labels.items() if v == pid), ""))
        self._show_mode("playlists", fetch=False)
        self._render_playlist_choices()
        self._start_browse("playlist", pid)

    def _on_select_playlist(self, label: str):
        pid = self._playlist_labels.get(label)
        if pid:
            self._choose_playlist_id(pid)

    def _rename_playlist_async(self):
        if self._mutation_running or self._scan_running:
            self._notify("warning", "Finish the current action before renaming a playlist.")
            return
        playlist = next((p for p in self._playlists if p["id"] == self._selected_playlist_id), None)
        if not playlist:
            self._notify("warning", "Choose an owned playlist to rename.")
            return
        title = simpledialog.askstring(
            "Rename Selected Playlist",
            f"Enter a new title for '{playlist['title']}' ({playlist['id']}).",
            initialvalue=playlist["title"], parent=self)
        if title is None:
            return
        title = title.strip()
        if not title or len(title) > 150:
            self._notify("warning", "Enter a playlist title of 1–150 characters.")
            return
        if title == playlist["title"]:
            return
        if not messagebox.askyesno("Confirm playlist rename",
                f"Rename '{playlist['title']}' ({playlist['id']}) to '{title}'?", parent=self):
            return
        self._mutation_running = True
        self._scan_cancel = threading.Event()
        self.stop_btn.configure(state="normal", fg_color="#C0392B", text="Stop Action")
        self.show_progress()
        self._notify("running", f"Renaming '{playlist['title']}'…")
        threading.Thread(target=self._rename_playlist_worker,
                args=(playlist["id"], playlist["title"], title, self._scan_cancel), daemon=True).start()

    def _rename_playlist_worker(self, playlist_id, old_title, new_title, cancel):
        budget = RequestBudget.start(180, cancel)
        try:
            title = rename_playlist(self._ensure_youtube(budget), playlist_id=playlist_id,
                                    expected_title=old_title, new_title=new_title, budget=budget)
        except InterruptedError:
            self.post_ui(self._finish_rename, "warning", "Rename stopped before sending any change.")
        except Exception as exc:
            self.post_ui(self._finish_rename, "warning", f"Could not verify the rename: {exc}")
        else:
            self.post_ui(self._finish_rename, "success", f"Renamed playlist to '{title}'.")

    def _finish_rename(self, kind, notice):
        self._mutation_running = False
        self.stop_btn.configure(state="disabled", fg_color="#565656", text="Stop Scan / Action")
        self.hide_progress()
        self._playlist_next_notice = (kind, notice)
        if self._ui_mode == "playlists":
            self._refresh_after_action = (kind, notice, [])
        self._load_playlists_async()

    def _create_playlist_async(self):
        if self._mutation_running or self._scan_running:
            self._notify("warning", "Finish the current action before creating a playlist.")
            return
        title = (self._new_title_var.get() or "").strip()
        if not title:
            self._notify("warning", "Enter a playlist name before selecting Create.")
            return
        privacy = self._new_visibility_var.get()
        if privacy not in {"private", "unlisted", "public"}:
            self._notify("error", "Choose a valid playlist visibility.")
            return
        self._mutation_running = True
        self._scan_cancel = threading.Event()
        self.stop_btn.configure(state="normal", fg_color="#C0392B", text="Stop Action")
        self._notify("running", f"Creating playlist '{title}'…")
        threading.Thread(target=self._create_playlist_thread, args=(title, privacy), daemon=True).start()

    def _create_playlist_thread(self, title: str, privacy: str = "private"):
        budget = RequestBudget.start(180, self._scan_cancel)
        try:
            youtube = self._ensure_youtube(budget)
            def make(artifact):
                request = youtube.playlists().insert(part="snippet,status", body={
                    "snippet": {"title": title}, "status": {"privacyStatus": privacy}})
                budget.check()
                try:
                    resp = request.execute()
                except Exception as exc:
                    if mutation_may_have_succeeded(exc):
                        raise RuntimeError("Creation outcome uncertain. Refresh playlists before retrying.") from exc
                    raise
                pid = resp.get("id")
                if not pid:
                    raise RuntimeError("YouTube did not return a playlist ID. Refresh before retrying.")
                artifact.set_output("playlist_id", pid)
                return pid
            pid = run_with_artifact(
                artifact_path=str(settings_dir() / "last_run_playlist_manager.json"),
                tool="playlist_create", inputs={"title":title, "visibility":privacy},
                log_path=str(settings_dir() / "launcher_log.txt"), preflight=False, fn=make)
            def done():
                self._mutation_running = False
                self.stop_btn.configure(state="disabled", fg_color="#565656", text="Stop Scan / Action")
                self._create_select_id = pid
                self._created_name = title
                self._notify("success", f"Created '{title}' ({privacy}). Now select videos to add.")
                self._load_playlists_async()
            self.post_ui(done)
        except Exception as exc:
            def failed(message=str(exc)):
                self._mutation_running = False
                self.stop_btn.configure(state="disabled", fg_color="#565656", text="Stop Scan / Action")
                self._notify("error", f"Could not create playlist: {message}")
            self.post_ui(failed)

    def _stop_scan(self):
        if not (self._scan_running or self._mutation_running):
            return
        self._scan_cancel.set()
        self.stop_btn.configure(state="disabled", fg_color="#565656", text="Stop Scan / Action")
        self._notify("warning", "Stop requested — current YouTube request may finish; completed changes remain.")

    def _scan_finished(self, count=None, error=None):
        self._scan_running = False
        self.hide_progress()
        self.stop_btn.configure(state="disabled", fg_color="#565656", text="Stop Scan / Action")
        self.suggest_btn.configure(state="normal")
        if error:
            self._notify("error", f"Suggestion scan failed: {error}")
        elif self._scan_cancel.is_set():
            self._notify("warning", "Suggestion scan stopped; no changes were made.")
        else:
            self._notify("success", f"Suggestion scan complete: {count or 0} candidates. No playlists changed.")

    def _suggest_async(self):
        if self._scan_running or self._mutation_running:
            return
        if not self._selected_playlist_id:
            messagebox.showerror("Playlist", "Please select a playlist first.")
            return
        self._scan_cancel.clear()
        self._scan_running = True
        self.suggest_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal", fg_color="#C0392B", text="Stop Scan")
        self.clear_log()
        self.show_progress()
        self._notify("running", "Scanning for playlist suggestions…")
        self._clear_suggestions()
        # Snapshot all Tk state on UI thread — workers must not read widgets.
        playlist = next((p for p in self._playlists if p.get("id") == self._selected_playlist_id), {})
        args = (playlist.get("title", ""), int(self._scan_limit_var.get()),
                bool(self._expand_var.get()), self._queue_csv_var.get().strip(),
                self._queue_title_field_var.get().strip(),
                list(self._queue_rows))
        threading.Thread(target=self._suggest_thread, args=args, daemon=True).start()

    def _suggest_thread(self, playlist_title, limit, expand, csv_path, title_field, queue_rows):
        try:
            budget = RequestBudget.start(300, self._scan_cancel)
            yt = self._ensure_youtube(budget)
            videos = self._fetch_recent_uploads(yt, limit=limit, expand=expand, budget=budget)
            if self._scan_cancel.is_set():
                self.post_ui(self._scan_finished)
                return
            self._uploads = videos

            ch_sugs = suggest_from_channel(playlist_title=playlist_title, videos=videos)

            q_sugs: List[Suggestion] = []
            if csv_path and os.path.isfile(csv_path) and queue_rows and title_field:
                q_sugs = suggest_from_queue_csv(playlist_title=playlist_title,
                                                rows=queue_rows, title_field=title_field)

            # merge, prefer do_fit, stable order
            all_sugs = sorted(ch_sugs + q_sugs, key=lambda s: (0 if s.confidence == "do_fit" else 1, s.source, s.title.lower()))

            if not self._scan_cancel.is_set():
                self.post_ui(lambda: self._render_suggestions(all_sugs))
            self.post_ui(lambda: self._scan_finished(len(all_sugs)))
        except InterruptedError:
            self.post_ui(self._scan_finished)
        except Exception as e:
            self.post_ui(lambda err=str(e): self._scan_finished(error=err))
            self.post_ui(lambda err=str(e): self.log(f"Suggest failed: {err}", "error"))

    def _fetch_recent_uploads(self, yt, *, limit: int, expand: bool, stop_event=None, budget=None) -> List[ChannelVideo]:
        budget = budget or RequestBudget.start(300, stop_event or self._scan_cancel)
        ch = budget.read(yt.channels().list(part="contentDetails", mine=True), attempts=3)
        items = ch.get("items", [])
        if not items:
            return []
        uploads_pl = (((items[0] or {}).get("contentDetails", {}) or {}).get("relatedPlaylists", {}) or {}).get("uploads")
        if not uploads_pl:
            return []

        out: List[ChannelVideo] = []
        page_token = None
        seen_tokens = set()
        while True:
            req = yt.playlistItems().list(
                part="snippet",
                playlistId=uploads_pl,
                maxResults=50,
                pageToken=page_token,
            )
            resp = budget.read(req, attempts=3)
            for it in resp.get("items", []):
                sn = it.get("snippet", {}) or {}
                rid = sn.get("resourceId", {}) or {}
                vid = rid.get("videoId", "")
                title = sn.get("title", "")
                pub = sn.get("publishedAt", "")
                if vid and title and title != "Private video" and title != "Deleted video":
                    out.append(ChannelVideo(video_id=vid, title=title, published_at=pub))
                    if not expand and len(out) >= limit:
                        return out
            page_token = resp.get("nextPageToken")
            if not page_token:
                break
            if page_token in seen_tokens:
                raise RuntimeError("YouTube repeated a video page token. Refresh to try again.")
            seen_tokens.add(page_token)
        return out

    def _clear_suggestions(self):
        if not hasattr(self, "_scroll") or not self._scroll.winfo_exists():
            self._checks = []
            return
        for w in self._scroll.winfo_children():
            try:
                w.destroy()
            except Exception:
                pass
        self._checks = []

    def _render_suggestions(self, sugs: List[Suggestion]):
        if not hasattr(self, "_scroll") or not self._scroll.winfo_exists():
            return  # Suggestions window was closed while the scan was running.
        self._clear_suggestions()
        if not sugs:
            self.log("No suggestions found.", "info")
            return

        for s in sugs:
            v = ctk.BooleanVar(value=(s.source == "channel" and s.confidence == "do_fit"))
            fr = ctk.CTkFrame(self._scroll)
            fr.pack(fill="x", padx=6, pady=4)
            cb = ctk.CTkCheckBox(fr, text="", variable=v)
            cb.pack(side="left", padx=(8, 6), pady=6)
            title = ctk.CTkLabel(fr, text=s.title, anchor="w", justify="left")
            title.pack(side="left", fill="x", expand=True, padx=6)
            meta = f"{s.source.upper()}  |  {s.confidence.upper()}  |  {s.reason}"
            ctk.CTkLabel(fr, text=meta, text_color="gray", anchor="e").pack(side="right", padx=8)
            if s.source == "channel" and s.key:
                ctk.CTkButton(fr, text="Watch", width=65,
                              command=lambda vid=s.key: webbrowser.open(
                                  "https://www.youtube.com/watch?v=" + vid)).pack(side="right", padx=4)
            self._checks.append((s, v))

        self.log(f"Rendered {len(sugs)} suggestions.", "info")

    def _add_selected_async(self):
        if self._mutation_running or self._scan_running:
            return
        if not self._selected_playlist_id:
            messagebox.showerror("Playlist", "Please select a playlist first.")
            return
        selected = [s for (s, v) in self._checks if v.get() and s.source == "channel"]
        if not selected:
            messagebox.showerror("Nothing selected", "Select at least one CHANNEL suggestion to add.")
            return
        if not messagebox.askyesno("Confirm", f"Add {len(selected)} video(s) to playlist?"):
            return
        self._mutation_running = True
        pid = self._selected_playlist_id  # stable snapshot for worker
        self._scan_cancel.clear()
        self.stop_btn.configure(state="normal", fg_color="#C0392B", text="Stop Action")
        self.show_progress()
        self.set_status("Adding…")
        threading.Thread(target=self._add_selected_thread, args=(selected, pid), daemon=True).start()

    def _add_selected_thread(self, selected: List[Suggestion], pid: str):
        try:
            budget = RequestBudget.start(300, self._scan_cancel)
            yt = self._ensure_youtube(budget)
            report = manage_videos(yt, operation="add", destination_id=pid,
                                   video_ids=[s.key for s in selected], budget=budget)
            self.post_ui(lambda r=report: self._finish_mutation(r))
        except InterruptedError:
            self.post_ui(self._finish_mutation, MutationReport(operation="add", cancelled=True))
        except Exception as exc:
            self.post_ui(lambda err=str(exc): self._finish_mutation(error=err))

    # --- Direct playlist membership browsing / management -----------------
    def _build_membership_controls(self):
        area = self._right
        self._browse_status = ctk.StringVar(value="Choose a playlist to see its members.")
        ctk.CTkLabel(area, text="VIDEOS IN SELECTED PLAYLIST", anchor="w",
            font=ctk.CTkFont(size=14, weight="bold")).grid(
            row=0, column=0, sticky="ew", padx=8, pady=(8, 3))
        ctk.CTkLabel(area, textvariable=self._browse_status, anchor="w",
            wraplength=590, justify="left").grid(row=1, column=0, sticky="ew", padx=8, pady=2)
        controls = ctk.CTkFrame(area, fg_color="transparent")
        controls.grid(row=2, column=0, sticky="ew", padx=6, pady=(2, 3))
        controls.grid_columnconfigure(0, weight=1)
        self._member_filter_var = ctk.StringVar(value="")
        ctk.CTkEntry(controls, textvariable=self._member_filter_var,
            placeholder_text="Search playlist members", height=28).grid(
            row=0, column=0, sticky="ew", padx=3)
        ctk.CTkButton(controls, text="All shown", width=72,
            command=lambda: self._check_all(True)).grid(row=0, column=1, padx=2)
        ctk.CTkButton(controls, text="None", width=47,
            command=lambda: self._check_all(False)).grid(row=0, column=2, padx=2)
        self._member_count = ctk.StringVar(value="0 members loaded")
        ctk.CTkLabel(controls, textvariable=self._member_count, anchor="w").grid(
            row=1, column=0, columnspan=3, sticky="ew", padx=3)
        self._members_scroll = ctk.CTkScrollableFrame(area, label_text="Playlist members")
        self._members_scroll.grid(row=3, column=0, sticky="nsew", padx=5, pady=(2, 4))
        self._members_scroll.grid_columnconfigure(0, weight=1)
        self._member_filter_var.trace_add("write", lambda *_: self._render_members())

        actions = ctk.CTkFrame(area, fg_color="transparent")
        actions.grid(row=4, column=0, sticky="ew", padx=7, pady=(1, 3))
        actions.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkButton(actions, text="Add Videos to this Playlist",
            command=self._add_videos_to_current, height=31).grid(
            row=0, column=0, sticky="ew", padx=3, pady=2)
        ctk.CTkButton(actions, text="Remove Selected Membership",
            command=lambda: self._manage_async("remove", True), height=31,
            fg_color="#80543E").grid(row=0, column=1, sticky="ew", padx=3, pady=2)
        self._advanced_open = False
        # Copying all members is a first-class action, not hidden under Advanced.
        copy_row = ctk.CTkFrame(actions, fg_color="transparent")
        copy_row.grid(row=1, column=0, columnspan=2, sticky="ew", padx=3, pady=(4, 1))
        copy_row.grid_columnconfigure(0, weight=1)
        self._destination_var = ctk.StringVar(value="Select destination…")
        self._destination_menu = ctk.CTkOptionMenu(copy_row,
            values=["Select destination…"], variable=self._destination_var)
        self._destination_menu.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self._copy_all_btn = ctk.CTkButton(copy_row,
            text="Copy All Videos To Destination (Keep Source)",
            command=self._copy_all_to_destination, height=30)
        self._copy_all_btn.grid(row=0, column=1, sticky="ew")
        self._advanced_btn = ctk.CTkButton(actions, text="Advanced: Copy / Move…",
            command=self._toggle_advanced, height=28)
        self._advanced_btn.grid(row=2, column=0, columnspan=2, sticky="ew", padx=3, pady=2)
        self._advanced_frame = ctk.CTkFrame(area, fg_color="transparent")
        self._advanced_frame.grid(row=5, column=0, sticky="ew", padx=7, pady=(1, 5))
        self._advanced_frame.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkLabel(self._advanced_frame,
            text="Advanced copy/move uses the destination selected above.",
            anchor="w").grid(row=0, column=0, columnspan=2, sticky="ew")
        for index, (title, action, selected_only) in enumerate((
            ("Copy Selected", "copy", True), ("Copy All", "copy", False),
            ("Move Selected", "move", True), ("Move All", "move", False),
        )):
            ctk.CTkButton(self._advanced_frame, text=title,
                command=lambda a=action, o=selected_only: self._manage_async(a, o),
                height=28).grid(row=1 + index//2, column=index%2, sticky="ew", padx=3, pady=2)
        self._direct_video_var = ctk.StringVar(value="")
        ctk.CTkEntry(self._advanced_frame, textvariable=self._direct_video_var,
            placeholder_text="YouTube video URL or 11-character ID", height=28).grid(
            row=3, column=0, columnspan=2, sticky="ew", padx=3, pady=(6, 2))
        ctk.CTkButton(self._advanced_frame, text="Add Video URL to Selected Playlist",
            command=self._add_direct_video_async, height=28).grid(
            row=4, column=0, columnspan=2, sticky="ew", padx=3, pady=2)
        self._advanced_frame.grid_remove()

    def _update_playlist_choices(self, playlists):
        labels = playlist_choice_labels(playlists)
        self._playlist_labels = labels
        values = list(labels) or [""]
        self._playlist_menu.configure(values=values)
        self._destination_menu.configure(values=["Select destination…"] + list(labels))
        if self._destination_var.get() not in labels:
            self._destination_var.set("Select destination…")
        self._render_playlist_choices()
        self._render_destinations()

    def _view_playlist_async(self):
        pid = self._selected_playlist_id
        if not pid:
            messagebox.showerror("Select playlist", "Choose an existing playlist first.", parent=self)
            return
        self._start_browse("playlist", pid)

    def _browse_channel_async(self):
        self._preserve_action_feedback = False
        self._start_browse("channel", "")

    def _start_browse(self, mode: str, pid: str):
        if self._mutation_running or (self._scan_running and not self._browse_loading):
            self._notify("warning", "Finish the current operation before refreshing.")
            return
        if mode == "playlist" and (mode, pid) != (self._browse_mode, self._viewed_playlist_id):
            self._member_filter_var.set("")
        if self._browse_loading:
            self._scan_cancel.set()
        self._scan_cancel = threading.Event()
        cancel = self._scan_cancel
        self._browse_serial += 1
        serial = self._browse_serial
        self._scan_running = True
        self._browse_loading = True
        self._browse_mode = mode
        self._viewed_playlist_id = pid
        if mode == "playlist":
            self._browse_videos = []
            self._member_selection.clear()
            self._render_members()
            self._browse_status.set("Loading selected playlist members…")
        else:
            self._library_loaded = False
            self._library_count.set("Loading all YouTube uploads and visibility…")
        self.stop_btn.configure(state="normal", fg_color="#C0392B", text="Stop Scan")
        self.show_progress()
        self._notify("running", "Loading " + ("playlist members" if mode == "playlist" else "all channel videos") + "…")
        threading.Thread(target=self._browse_worker,
            args=(mode, pid, serial, cancel), daemon=True).start()

    def _browse_worker(self, mode: str, pid: str, serial: int, cancel):
        try:
            budget = RequestBudget.start(300, cancel)
            yt = self._ensure_youtube(budget)
            if mode == "playlist":
                videos = playlist_videos(yt, pid, budget=budget)
            else:
                from cot_core.playlist_library import channel_videos
                videos = channel_videos(yt, stop_event=cancel, budget=budget)
            cancelled = cancel.is_set()
            self.post_ui(lambda v=videos, c=cancelled: self._browse_done(
                mode, pid, v, c, serial=serial))
        except InterruptedError:
            self.post_ui(lambda: self._browse_done(mode, pid, [], True, serial=serial))
        except Exception as exc:
            self.post_ui(lambda e=str(exc): self._browse_done(
                mode, pid, [], False, e, serial))

    def _browse_done(self, mode, pid, videos, cancelled=False, error="", serial=None):
        if serial is not None and serial != self._browse_serial:
            return
        self._browse_loading = False
        self._scan_running = False
        self.hide_progress()
        self.stop_btn.configure(state="disabled", fg_color="#565656", text="Stop Scan / Action")
        if error:
            self._refresh_after_action = None
            self._notify("error", f"Could not load {mode} videos: {error}")
            if mode == "playlist": self._browse_status.set("Load failed; choose Refresh Current List to retry.")
            return
        if cancelled:
            self._refresh_after_action = None
            self._notify("warning", "Video loading was stopped; the list may be incomplete. Refresh to retry.")
            if mode == "playlist": self._browse_status.set("Load stopped; refresh to retry.")
            return
        if mode == "channel":
            self._library_videos = videos
            self._library_loaded = True
            valid = {v["video_id"] for v in videos}
            self._library_selection.intersection_update(valid)
            self._render_library()
            self._notify("success", f"Loaded {len(videos)} YouTube uploads. Checking their playlist memberships…")
            if self._playlists:
                self._refresh_memberships_async()
        else:
            self._browse_videos = videos
            self._member_selection.clear()
            self._render_members()
            title = next((p["title"] for p in self._playlists if p["id"] == pid), pid)
            self._browse_status.set(f"{len(videos)} video(s) in '{title}'. Select entries to manage memberships.")
            if self._refresh_after_action:
                kind, message, details = self._refresh_after_action
                self._refresh_after_action = None
                self._notify(kind, message + f" Playlist list refreshed ({len(videos)} members).", details)
            else:
                self._notify("success", f"Loaded {len(videos)} video(s) in '{title}'.")

    def _refresh_memberships_async(self):
        """Refresh membership labels separately so channel videos remain usable."""
        if not self._library_loaded:
            return
        self._membership_cancel.set()
        self._membership_cancel = threading.Event()
        cancel = self._membership_cancel
        self._membership_serial += 1
        serial = self._membership_serial
        self._membership_loaded = False
        self._membership_errors = {}
        playlists = [dict(p) for p in self._playlists]  # Tk thread snapshot
        if not playlists:
            self._membership_index = {}
            self._membership_loaded = True
            self._render_library()
            return
        self._render_library()
        threading.Thread(target=self._memberships_worker,
            args=(playlists, serial, cancel), daemon=True).start()

    def _memberships_worker(self, playlists, serial, cancel):
        from cot_core.playlist_library import video_playlist_memberships
        try:
            budget = RequestBudget.start(300, cancel)
            index, errors = video_playlist_memberships(self._ensure_youtube(budget), playlists,
                                                       stop_event=cancel, budget=budget)
            self.post_ui(lambda: self._memberships_done(serial, index, errors, cancel))
        except Exception as exc:
            self.post_ui(lambda e=str(exc): self._memberships_done(
                serial, {}, {"*": e}, cancel))

    def _memberships_done(self, serial, index, errors, cancel):
        if serial != self._membership_serial or cancel.is_set():
            return
        self._membership_index = index
        self._membership_errors = errors
        self._membership_loaded = True
        self._render_library()
        if self._preserve_action_feedback:
            # Do not replace a completed Add/Copy receipt with background refresh text.
            if errors:
                self.log("Membership labels incomplete after action: " + str(errors), "error")
            return
        if errors:
            self._notify("warning", f"Video list loaded; memberships could not be checked for "
                f"{len(errors)} playlist(s). Unknown memberships are marked—not shown as none.",
                [f"{pid}: {error}" for pid, error in errors.items()])
        elif self._ui_mode == "videos":
            self._notify("success", f"Loaded {len(self._library_videos)} videos and verified "
                f"membership in {len(self._playlists)} playlists.")

    def _render_members(self):
        if not hasattr(self, "_members_scroll"):
            return
        query = self._member_filter_var.get().casefold().strip()
        filtered = [v for v in self._browse_videos if query in (v.title + " " + v.video_id).casefold()]
        self._member_count.set(f"Showing {len(filtered)} of {len(self._browse_videos)} members"
            f" · {len(self._member_selection)} selected")
        for widget in self._members_scroll.winfo_children():
            widget.destroy()
        self._browse_checks = []
        for video in filtered:
            row = ctk.CTkFrame(self._members_scroll)
            row.pack(fill="x", padx=4, pady=(1, 2))
            checked = ctk.BooleanVar(value=video.video_id in self._member_selection)
            def toggle(vid=video.video_id, value=checked):
                if value.get(): self._member_selection.add(vid)
                else: self._member_selection.discard(vid)
                self._member_count.set(f"Showing {len(filtered)} of {len(self._browse_videos)} members"
                    f" · {len(self._member_selection)} selected")
            ctk.CTkCheckBox(row, text="", variable=checked, command=toggle,
                width=27).pack(side="left", padx=(5, 2), pady=5)
            ctk.CTkButton(row, text="Watch", width=57,
                command=lambda vid=video.video_id: webbrowser.open(
                    "https://www.youtube.com/watch?v=" + vid)).pack(side="right", padx=4)
            label = ctk.CTkLabel(row, text=video.title, anchor="w", justify="left",
                wraplength=max(180, self._members_scroll.winfo_width()-140))
            label.pack(side="left", padx=4, fill="x", expand=True)
            label.bind("<Button-1>", lambda event, var=checked, action=toggle:
                (var.set(not var.get()), action()))
            self._browse_checks.append((video, checked))

    def _check_all(self, selected: bool):
        if selected:
            # 'All shown' must honor the current filter, especially before
            # destructive Remove Selected; never check hidden playlist members.
            query = self._member_filter_var.get().casefold().strip()
            self._member_selection.update(v.video_id for v in self._browse_videos
                if query in (v.title + " " + v.video_id).casefold())
        else:
            self._member_selection.clear()
        self._render_members()

    def _selected_ids(self, only_selected: bool):
        return list(dict.fromkeys(v.video_id for v in self._browse_videos
                                  if not only_selected or v.video_id in self._member_selection))

    def _copy_all_to_destination(self):
        """Copy every current source member; never remove source membership."""
        if self._ui_mode != "playlists" or not self._selected_playlist_id:
            self._notify("warning", "Select a source playlist in Manage Playlists first.")
            return
        if self._browse_loading or self._browse_mode != "playlist" or self._viewed_playlist_id != self._selected_playlist_id:
            self._notify("warning", "Wait for the selected source playlist to finish loading.")
            return
        destination = self._playlist_labels.get(self._destination_var.get(), "")
        if not destination:
            self._notify("warning", "Choose a destination playlist above Copy All Videos.")
            return
        if destination == self._selected_playlist_id:
            self._notify("warning", "Choose a different destination; the source playlist is already assigned.")
            return
        source_title = next((p["title"] for p in self._playlists if p["id"] == self._selected_playlist_id), self._selected_playlist_id)
        dest_title = next((p["title"] for p in self._playlists if p["id"] == destination), destination)
        self._notify("info", f"Copying '{source_title}' → '{dest_title}' keeps the source playlist intact.")
        self._manage_async("copy", False)

    def _add_direct_video_async(self):
        if self._mutation_running or self._scan_running:
            self._notify("warning", "Finish the current operation first.")
            return
        vid = parse_video_id(self._direct_video_var.get())
        if not vid:
            self._notify("warning", "Enter a valid YouTube video URL or 11-character ID.")
            return
        if not self._selected_playlist_id:
            self._notify("warning", "Choose the destination playlist first.")
            return
        self._mutation_running = True
        self._scan_cancel = threading.Event()
        self.show_progress()
        self.stop_btn.configure(state="normal", fg_color="#C0392B", text="Stop Action")
        self._notify("running", f"Adding video {vid} to selected playlist…")
        threading.Thread(target=self._assign_worker,
            args=([vid], [self._selected_playlist_id], self._scan_cancel), daemon=True).start()

    def _manage_async(self, operation: str, only_selected: bool, direct=None):
        if self._scan_running or self._mutation_running:
            self._notify("warning", "Finish the current operation first.")
            return
        ids = direct if direct is not None else self._selected_ids(only_selected)
        if not ids:
            self._notify("warning", "Select playlist videos first.")
            return
        source = self._selected_playlist_id
        destination = self._playlist_labels.get(self._destination_var.get(), "")
        if not source:
            self._notify("warning", "Choose a source playlist first.")
            return
        if operation not in {"remove", "move", "copy"}:
            self._notify("error", "Unsupported advanced playlist operation.")
            return
        if operation != "remove" and not destination:
            self._notify("warning", "Choose a destination playlist for copy or move.")
            return
        if operation in {"copy", "move"} and destination == source:
            self._notify("warning", "Choose a different destination playlist.")
            return
        if operation in {"move", "remove"}:
            explanation = ("Remove playlist membership only. Videos remain on YouTube and in every other playlist."
                if operation == "remove" else
                "First add to and verify destination; only then remove from the original playlist.")
            if not messagebox.askyesno(f"Confirm {operation}",
                f"{operation.title()} {len(ids)} membership(s)?\n\n{explanation}", parent=self):
                self._notify("info", "Action canceled; no changes requested.")
                return
        self._active_manage_context = (
            next((p["title"] for p in self._playlists if p["id"] == source), source),
            next((p["title"] for p in self._playlists if p["id"] == destination), destination),
        )
        self._mutation_running = True
        self._scan_cancel = threading.Event()
        self.stop_btn.configure(state="normal", fg_color="#C0392B", text="Stop Action")
        self.show_progress()
        self._notify("running", f"{operation.title()} in progress for {len(ids)} video(s)…")
        threading.Thread(target=self._manage_worker,
            args=(operation, ids, source, destination), daemon=True).start()

    def _manage_worker(self, operation, ids, source, destination):
        try:
            budget = RequestBudget.start(300, self._scan_cancel)
            report = manage_videos(self._ensure_youtube(budget), operation=operation, video_ids=ids,
                source_id=source, destination_id=destination, budget=budget,
                progress=lambda vid: self.post_ui(lambda v=vid: self.set_status(f"{operation.title()}: {v}")))
            self.post_ui(lambda r=report: self._finish_mutation(r))
        except InterruptedError:
            self.post_ui(self._finish_mutation, MutationReport(operation=operation, cancelled=True))
        except Exception as exc:
            self.post_ui(lambda err=str(exc): self._finish_mutation(error=err))

    def _finish_mutation(self, report=None, error=""):
        from cot_core.playlist_library import action_feedback
        self._mutation_running = False
        self.stop_btn.configure(state="disabled", fg_color="#565656", text="Stop Scan / Action")
        self.hide_progress()
        if error:
            self._notify("error", f"Playlist action failed: {error}")
            return
        source_name, destination_name = getattr(self, "_active_manage_context", ("", ""))
        details = [f"{report.operation.title()} membership: {source_name} → {destination_name}".strip()]
        details.extend(self._membership_details(report))
        details.extend(f"ALREADY PRESENT / SKIPPED {vid}" for vid in report.skipped)
        details.extend(f"FAILED {vid}: {why}" for vid, why in report.failures.items())
        confirmed = sum(item.status == "confirmed" for item in report.outcomes)
        kind, summary = action_feedback(report.operation.title(), confirmed, len(report.skipped),
                                        len(report.failures), report.cancelled)
        self._notify(kind, summary, details)
        self._preserve_action_feedback = True
        self.log(report.summary(), "error" if report.failures else "success")
        if report.refresh_needed:
            self._refresh_memberships_async()
        for line in details:
            self.log(line, "info")
        if self._ui_mode == "playlists" and self._selected_playlist_id:
            self._refresh_after_action = (kind, summary, details)
            self._view_playlist_async_by_id(self._selected_playlist_id)

    @staticmethod
    def _membership_details(report):
        for item in report.outcomes:
            details = f"{item.action.upper()}: {item.video_id} in {item.playlist_id}"
            if item.item_id:
                details += f" (item {item.item_id})"
            if item.status == "unknown":
                yield f"UNCONFIRMED {details}. Refresh before retrying."
            elif item.status == "failed":
                yield f"FAILED {details}: {item.detail}"
            else:
                yield f"CONFIRMED {details}"

    def _view_playlist_async_by_id(self, pid: str):
        self._start_browse("playlist", pid)

    def _build_create_playlist(self, parent, row):
        group = ctk.CTkFrame(parent, fg_color="transparent")
        group.grid(row=row, column=0, sticky="ew", padx=8, pady=(0, 7))
        group.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(group, text="Create new playlist", anchor="w").grid(
            row=0, column=0, columnspan=2, sticky="ew", pady=(0, 3))
        ctk.CTkEntry(group, textvariable=self._new_title_var,
            placeholder_text="Playlist name", height=29).grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        ctk.CTkOptionMenu(group, values=["private", "unlisted", "public"],
            variable=self._new_visibility_var, width=105, height=29).grid(
            row=2, column=0, sticky="w", padx=(0, 5))
        ctk.CTkButton(group, text="Create", command=self._create_playlist_async,
            height=29, width=95).grid(row=2, column=1, sticky="ew")

    def _build_library_controls(self):
        area = self._library_left
        ctk.CTkLabel(area, text="ALL UPLOADED VIDEOS", anchor="w",
            font=ctk.CTkFont(size=14, weight="bold")).grid(
            row=0, column=0, sticky="ew", padx=9, pady=(8, 3))
        ctk.CTkLabel(area, text="Select videos; their existing playlists will not change.",
            anchor="w").grid(row=1, column=0, sticky="ew", padx=9, pady=1)
        filters = ctk.CTkFrame(area, fg_color="transparent")
        filters.grid(row=2, column=0, sticky="ew", padx=7, pady=3)
        filters.grid_columnconfigure(0, weight=1)
        self._library_filter_var = ctk.StringVar(value="")
        self._library_visibility_var = ctk.StringVar(value="All")
        self._library_sort_var = ctk.StringVar(value="Newest first")
        ctk.CTkEntry(filters, textvariable=self._library_filter_var,
            placeholder_text="Search title, description, tags or ID", height=28).grid(
            row=0, column=0, sticky="ew", padx=2)
        ctk.CTkButton(filters, text="Clear", width=52, height=28,
            command=lambda: self._library_filter_var.set("")).grid(row=0, column=1, padx=2)
        ctk.CTkOptionMenu(filters, variable=self._library_visibility_var,
            values=["All", "public", "private", "unlisted", "unknown"],
            width=115, height=28, command=lambda *_: self._render_library()).grid(
            row=1, column=0, sticky="w", pady=(5, 1))
        ctk.CTkOptionMenu(filters, variable=self._library_sort_var,
            values=["Newest first", "Oldest first", "Title A–Z", "Title Z–A"],
            width=145, height=28, command=lambda *_: self._render_library()).grid(
            row=1, column=1, sticky="e", pady=(5, 1))
        self._library_filter_var.trace_add("write", lambda *_: self._render_library())
        self._library_scroll = ctk.CTkScrollableFrame(area, label_text="Your channel uploads")
        self._library_scroll.grid(row=3, column=0, sticky="nsew", padx=5, pady=(2, 4))
        self._library_scroll.grid_columnconfigure(0, weight=1)
        bottom = ctk.CTkFrame(area, fg_color="transparent")
        bottom.grid(row=4, column=0, sticky="ew", padx=7, pady=(1, 5))
        bottom.grid_columnconfigure(0, weight=1)
        self._library_count = ctk.StringVar(value="Loading channel uploads…")
        ctk.CTkLabel(bottom, textvariable=self._library_count, anchor="w").grid(
            row=0, column=0, sticky="ew")
        ctk.CTkButton(bottom, text="Select all shown", width=98,
            command=lambda: self._check_library(True)).grid(row=0, column=1, padx=2)
        ctk.CTkButton(bottom, text="None", width=47,
            command=lambda: self._check_library(False)).grid(row=0, column=2, padx=2)

        dest = self._library_right
        ctk.CTkLabel(dest, text="ASSIGN TO PLAYLISTS", anchor="w",
            font=ctk.CTkFont(size=14, weight="bold")).grid(
            row=0, column=0, sticky="ew", padx=9, pady=(8, 3))
        ctk.CTkLabel(dest, text="Choose one or more destinations; Add never moves videos.",
            anchor="w", justify="left", wraplength=330).grid(
            row=1, column=0, sticky="ew", padx=8, pady=(0, 3))
        self._dest_scroll = ctk.CTkScrollableFrame(dest, label_text="Destination playlists")
        self._dest_scroll.grid(row=2, column=0, sticky="nsew", padx=6, pady=(2, 3))
        self._dest_scroll.grid_columnconfigure(0, weight=1)
        self._dest_count = ctk.StringVar(value="0 playlists selected")
        ctk.CTkLabel(dest, textvariable=self._dest_count, anchor="w").grid(
            row=3, column=0, sticky="ew", padx=8)
        self._assign_btn = ctk.CTkButton(dest, text="Add Selected Videos to Checked Playlists",
            height=34, command=self._assign_async)
        self._assign_btn.grid(row=4, column=0, sticky="ew", padx=8, pady=(4, 5))
        ctk.CTkButton(dest, text="Create a Playlist…", height=29,
            command=lambda: self._show_mode("playlists", focus_create=True)).grid(
            row=5, column=0, sticky="ew", padx=8, pady=(0, 7))

    def _notify(self, kind: str, message: str, details=None):
        """Visible persistent operation result, no success or failure dialog."""
        self._feedback_details = list(details or [])
        self._feedback_var.set(message)
        colors = {"success":"#2FA572", "error":"#FF7676", "warning":"#E9B75B",
                  "running":"#78B9EB", "info":("#E1E1E1", "#303030")}
        color = colors.get(kind, colors["info"])
        self._feedback_label.configure(text_color=color)
        self._details_btn.configure(state="normal" if self._feedback_details else "disabled")
        self._feedback_details_box.configure(state="normal")
        self._feedback_details_box.delete("1.0", "end")
        if self._feedback_details:
            self._feedback_details_box.insert("1.0", "\n".join(self._feedback_details))
        self._feedback_details_box.configure(state="disabled")
        self._feedback_details_box.grid_remove()
        self._feedback_details_open = False
        self._details_btn.configure(text="Show Details")
        self.set_status(message)

    def _show_feedback_details(self):
        """Expand actionable results in-place: never create an obscured dialog."""
        if not self._feedback_details:
            return
        self._feedback_details_open = not self._feedback_details_open
        if self._feedback_details_open:
            self._feedback_details_box.grid()
            self._details_btn.configure(text="Hide Details")
        else:
            self._feedback_details_box.grid_remove()
            self._details_btn.configure(text="Show Details")

    def _show_mode(self, mode: str, fetch: bool = True, focus_create=False):
        if mode not in ("videos", "playlists"):
            raise ValueError("Unknown playlist manager mode")
        previous_mode = self._ui_mode
        self._ui_mode = mode
        self._library_page.grid_remove()
        self._manage_page.grid_remove()
        if mode == "videos":
            self._library_page.grid()
            self._videos_mode_btn.configure(fg_color="#246B9C")
            self._playlists_mode_btn.configure(fg_color="#454545")
            self.suggest_btn.configure(state="disabled")
            if fetch and not self._library_loaded and not self._browse_loading:
                self._browse_channel_async()
        else:
            self._manage_page.grid()
            self._videos_mode_btn.configure(fg_color="#454545")
            self._playlists_mode_btn.configure(fg_color="#246B9C")
            self.suggest_btn.configure(state="normal")
            if (fetch and previous_mode != "playlists" and self._selected_playlist_id
                    and not self._scan_running and not self._mutation_running):
                self._start_browse("playlist", self._selected_playlist_id)
            if focus_create:
                # No modal: click Create and enter a name in the visible form.
                self._notify("info", "Enter a playlist name below, choose its visibility, then Create.")
        return mode

    def _refresh_current(self):
        if self._ui_mode == "videos":
            self._browse_channel_async()
        elif self._selected_playlist_id:
            self._view_playlist_async_by_id(self._selected_playlist_id)
        else:
            self._load_playlists_async()

    def _render_destinations(self):
        if not hasattr(self, "_dest_scroll"):
            return
        for widget in self._dest_scroll.winfo_children():
            widget.destroy()
        valid = {p.get("id") for p in self._playlists}
        self._destination_selection.intersection_update(valid)
        self._destination_checks = []
        for i, playlist in enumerate(self._playlists):
            pid = playlist["id"]
            var = ctk.BooleanVar(value=pid in self._destination_selection)
            def toggle(p=pid, v=var):
                if v.get():
                    self._destination_selection.add(p)
                else:
                    self._destination_selection.discard(p)
                self._dest_count.set(f"{len(self._destination_selection)} destination playlist(s) selected")
            check = ctk.CTkCheckBox(self._dest_scroll,
                text=playlist.get("title") or pid, variable=var, command=toggle)
            check.grid(row=i, column=0, sticky="ew", padx=5, pady=5)
            self._destination_checks.append((pid, var))
        self._dest_count.set(f"{len(self._destination_selection)} destination playlist(s) selected")

    def _render_library(self):
        if not hasattr(self, "_library_scroll"):
            return
        from cot_core.playlist_library import filtered_videos
        filtered = filtered_videos(self._library_videos,
            self._library_filter_var.get(), self._library_visibility_var.get(),
            self._library_sort_var.get())
        canvas = getattr(self._library_scroll, "_parent_canvas", None)
        scroll_position = canvas.yview()[0] if canvas is not None else 0.0
        for widget in self._library_scroll.winfo_children():
            widget.destroy()
        self._library_checks = []
        for item in filtered:
            vid = item["video_id"]
            row = ctk.CTkFrame(self._library_scroll)
            row.pack(fill="x", padx=4, pady=(1, 2))
            selected = ctk.BooleanVar(value=vid in self._library_selection)
            def toggle(v=vid, state=selected):
                if state.get(): self._library_selection.add(v)
                else: self._library_selection.discard(v)
                self._update_library_count(len(filtered))
            ctk.CTkCheckBox(row, text="", variable=selected, command=toggle,
                width=26).pack(side="left", padx=(5, 2), pady=7)
            ctk.CTkButton(row, text="Watch", width=54, height=26,
                command=lambda v=vid: webbrowser.open("https://www.youtube.com/watch?v=" + v)
            ).pack(side="right", padx=5)
            detail = ctk.CTkFrame(row, fg_color="transparent")
            detail.pack(side="left", fill="x", expand=True, padx=2, pady=3)
            label = ctk.CTkLabel(detail, text=item["title"],
                anchor="w", justify="left", wraplength=max(180, self._library_scroll.winfo_width() - 150))
            label.pack(fill="x", anchor="w")
            metadata = f"{item['visibility'].title()}   ·   {(item.get('published_at') or '')[:10]}"
            ctk.CTkLabel(detail, text=metadata, anchor="w", justify="left",
                text_color=("#555555", "#C0C0C0")).pack(fill="x", anchor="w")
            member_ids = self._membership_index.get(vid, set())
            names = [p["title"] for p in self._playlists if p["id"] in member_ids]
            if not self._membership_loaded:
                memberships = "Playlists: checking…"
            elif self._membership_errors:
                memberships = "Playlists: " + (", ".join(names) if names else "none confirmed") + " (incomplete lookup)"
            else:
                memberships = "Playlists: " + (", ".join(names) if names else "None")
            ctk.CTkLabel(detail, text=memberships, anchor="w", justify="left",
                wraplength=max(180, self._library_scroll.winfo_width() - 160),
                text_color=("#555555", "#C0C0C0")).pack(fill="x", anchor="w")
            label.bind("<Button-1>", lambda e, value=selected, fn=toggle:
                (value.set(not value.get()), fn()))
            self._library_checks.append((item, selected))
        self._update_library_count(len(filtered))
        if canvas is not None:
            self.after_idle(lambda c=canvas, y=scroll_position: c.yview_moveto(y)
                if c.winfo_exists() else None)

    def _update_library_count(self, visible_count):
        self._library_count.set(f"Showing {visible_count} of {len(self._library_videos)} video(s)"
            f"  ·  {len(self._library_selection)} selected")

    def _check_library(self, selected: bool):
        from cot_core.playlist_library import filtered_videos
        if selected:
            self._library_selection.update(v["video_id"] for v in filtered_videos(
                self._library_videos, self._library_filter_var.get(),
                self._library_visibility_var.get(), self._library_sort_var.get()))
        else:
            self._library_selection.clear()
        self._render_library()

    def _add_videos_to_current(self):
        if not self._selected_playlist_id:
            self._notify("warning", "Choose a playlist before adding videos.")
            return
        self._destination_selection = {self._selected_playlist_id}
        # A new Add task must not reuse checked videos or a stale filter from
        # another playlist. This prevents accidental cross-playlist assignment.
        self._library_selection.clear()
        self._library_filter_var.set("")
        self._library_visibility_var.set("All")
        self._render_destinations()
        self._render_library()
        self._show_mode("videos")
        name = next((p["title"] for p in self._playlists
                     if p["id"] == self._selected_playlist_id), "selected playlist")
        self._notify("info", f"Select channel videos, then Add to '{name}'. "
            "Existing playlist memberships will be preserved.")

    def _toggle_advanced(self):
        self._advanced_open = not self._advanced_open
        if self._advanced_open:
            self._advanced_frame.grid()
            self._advanced_btn.configure(text="Hide Advanced Actions")
        else:
            self._advanced_frame.grid_remove()
            self._advanced_btn.configure(text="Advanced: Copy / Move…")

    def _assign_async(self):
        if self._mutation_running or self._scan_running:
            self._notify("warning", "Another operation is running. Please finish it first.")
            return
        ids = [v["video_id"] for v in self._library_videos
               if v["video_id"] in self._library_selection]
        pids = [p["id"] for p in self._playlists if p["id"] in self._destination_selection]
        if not ids:
            self._notify("warning", "Select one or more videos in All Videos first.")
            return
        if not pids:
            self._notify("warning", "Check one or more destination playlists first.")
            return
        self._mutation_running = True
        self._scan_cancel = threading.Event()
        self._assign_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal", fg_color="#C0392B", text="Stop Action")
        self.show_progress()
        self._notify("running", f"Adding {len(ids)} video(s) to {len(pids)} playlist(s)…")
        threading.Thread(target=self._assign_worker,
            args=(ids, pids, self._scan_cancel), daemon=True).start()

    def _assign_worker(self, ids, pids, cancel):
        from cot_core.playlist_membership import add_videos_to_playlists
        try:
            budget = RequestBudget.start(300, cancel)
            report = add_videos_to_playlists(self._ensure_youtube(budget),
                video_ids=ids, playlist_ids=pids, stop_event=cancel, budget=budget,
                progress=lambda pid, vid: self.post_ui(lambda p=pid, v=vid:
                    self.set_status(f"Adding {v} to playlist {p}…")))
            self.post_ui(lambda r=report: self._finish_assign(r))
        except InterruptedError:
            self.post_ui(self._finish_assign, MultiPlaylistReport(cancelled=True))
        except Exception as exc:
            self.post_ui(lambda e=str(exc): self._finish_assign(error=e))

    def _finish_assign(self, report=None, error=""):
        from cot_core.playlist_library import action_feedback
        self._mutation_running = False
        self._assign_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled", fg_color="#565656", text="Stop Scan / Action")
        self.hide_progress()
        if error:
            self._notify("error", f"Playlist assignment failed: {error}")
            return
        details = []
        for pid, result in report.destination_reports.items():
            title = next((p["title"] for p in self._playlists if p["id"] == pid), pid)
            details.append(f"{title} ({pid}): {result.summary()}")
            details.extend(self._membership_details(result))
            details.extend(f"  FAILED {vid}: {reason}" for vid, reason in result.failures.items())
        kind, summary = action_feedback("Playlist assignment", report.added, report.skipped,
                                        len(report.failures), report.cancelled)
        self._notify(kind, summary, details)
        self._preserve_action_feedback = True
        for line in details:
            self.log(line, "error" if "FAILED" in line else "info")
        if report.refresh_needed:
            self._refresh_memberships_async()
        if (self._ui_mode == "playlists" and self._selected_playlist_id
                and self._selected_playlist_id in report.destination_reports):
            self._refresh_after_action = (kind, summary, details)
            self._view_playlist_async_by_id(self._selected_playlist_id)


if __name__ == "__main__":
    try:
        install_global_crash_handler(
            tool="playlist_manager_gui",
            out_dir=SCRIPTS_DIR,
            log_path=os.path.join(SCRIPTS_DIR, "launcher_log.txt"),
        )
    except Exception:
        pass

    app = PlaylistManagerGui()
    app.mainloop()
