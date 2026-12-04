"""Graphical, non-terminal review/edit of existing videos on the user's YouTube channel."""
from __future__ import annotations
import os
import sys
import threading
import time
import webbrowser

SCRIPTS_DIR = os.environ.get("COT_SCRIPTS_DIR", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, SCRIPTS_DIR)

import customtkinter as ctk
from tkinter import messagebox
from cot_gui.cot_base_gui import CotBaseWindow, bring_dialog_to_front
from cot_gui.keyboard_navigation import scroll_into_view
from cot_core.window_geometry import fit_dialog_to_screen
from cot_core.crash_utils import install_global_crash_handler
from cot_core import live_metadata as live
from cot_core.youtube_requests import IndeterminateYouTubeUpdate, RequestBudget


class ViewEditGui(CotBaseWindow):
    def __init__(self):
        super().__init__(title="YouTube Metadata — Review / Edit Live",
                         subtitle="Select a video • edit manually or draft with AI • review before saving",
                         width=1180, height=730, scroll_options=False)
        # The previous one-column CTkScrollableFrame was not usable on Windows:
        # its embedded list consumed the viewport and jumping to the form failed.
        # No page-level scrolling: left video selector and right editor are independent.
        self.grid_rowconfigure(1, weight=1, minsize=120)
        self.grid_rowconfigure(3, weight=0, minsize=0)
        self.options_frame.grid_configure(sticky="nsew")
        self._log_box.master.grid_remove()
        width, _ = fit_dialog_to_screen(self, width=1230, height=760,
                                        min_width=560, min_height=400)
        self._compact_layout = width < 700
        self._youtube = None
        self._channel_id = ""
        self._videos = []
        self._loaded = None
        self._busy = False
        self._fetch_serial = 0
        self._cancel_requested = False
        self._operation = None
        self._visible_videos = []
        self._video_row_widgets = {}
        self._selected_video_id = ""
        self._save_states = {}  # video id -> (human-readable state, detail)
        self._unknown_updates = {}
        self._network_stop = threading.Event()
        self._save_changes = {}  # video id -> intended fields to verify
        self._initial_snapshot = None
        self._loaded_original = None
        self._focus_list_on_ready = False
        self._ai_request = None
        self._ai_preview_request = None
        self._ai_preview_dialog = None
        self._make_options()
        self._make_actions()
        # Toplevel bindtag receives Up/Down from buttons/scrollable list.
        # Entry/Text widgets retain their normal caret and text navigation.
        self.bind("<Up>", lambda event: self._navigate_videos(event, -1))
        self.bind("<Down>", lambda event: self._navigate_videos(event, +1))
        self.bind("<Destroy>", lambda event: self._ai_request.cancel()
                  if event.widget is self and self._ai_request is not None else None, add="+")
        self.after(200, self._refresh_channel)

    def _make_options(self):
        """No tall parent scroll: simultaneous video list and editable fields.

        This screen is deliberately designed for first-time Windows users.
        The list has its own scrollbar, while title/description and the AI action
        remain on right-hand tabs that cannot disappear below the list.
        """
        area = self.options_frame
        area.grid_columnconfigure(0, weight=2, minsize=170 if self._compact_layout else 250)
        area.grid_columnconfigure(1, weight=3, minsize=230 if self._compact_layout else 350)
        area.grid_rowconfigure(0, weight=1)

        left = ctk.CTkFrame(area)
        left.grid(row=0, column=0, sticky="nsew", padx=(6, 3), pady=5)
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(5, weight=1)
        ctk.CTkLabel(left, text="1. CHOOSE A YOUTUBE VIDEO",
                     font=ctk.CTkFont(size=15, weight="bold"), anchor="w").grid(
                         row=0, column=0, sticky="ew", padx=9, pady=(9, 3))
        ctk.CTkButton(left, text="Refresh My YouTube Videos", command=self._refresh_channel).grid(
            row=1, column=0, sticky="ew", padx=9, pady=(2, 4))
        self._query = ctk.StringVar(value="")
        search_row = ctk.CTkFrame(left, fg_color="transparent")
        search_row.grid(row=2, column=0, sticky="ew", padx=9, pady=(3, 2))
        search_row.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(search_row, text="Search / filter videos", anchor="w").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 2))
        ctk.CTkEntry(search_row, placeholder_text="Type video title or ID",
                     textvariable=self._query).grid(row=1, column=0, sticky="ew", padx=(0, 5))
        ctk.CTkButton(search_row, text="Clear", width=60,
                      command=lambda: self._query.set("")).grid(row=1, column=1)
        self._query.trace_add("write", lambda *_: self._show_video_list())
        sort_row = ctk.CTkFrame(left, fg_color="transparent")
        sort_row.grid(row=3, column=0, sticky="ew", padx=9, pady=(2, 1))
        sort_row.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(sort_row, text="Sort by", anchor="w").grid(row=0, column=0, padx=(0, 7))
        self._sort = ctk.StringVar(value="Newest first")
        ctk.CTkOptionMenu(sort_row, variable=self._sort,
            values=["Newest first", "Oldest first", "Title A–Z", "Title Z–A", "Visibility"],
            command=lambda _value: self._show_video_list()).grid(row=0, column=1, sticky="ew")
        self._list_status = ctk.StringVar(value="Connecting to YouTube…")
        ctk.CTkLabel(left, textvariable=self._list_status, anchor="w",
                     wraplength=370, justify="left").grid(row=4, column=0, sticky="ew", padx=9, pady=3)
        self._list = ctk.CTkScrollableFrame(left, label_text="Uploaded videos — select one")
        self._list.grid(row=5, column=0, sticky="nsew", padx=6, pady=(2, 8))
        self._list.grid_columnconfigure(0, weight=1)

        right = ctk.CTkFrame(area)
        right.grid(row=0, column=1, sticky="nsew", padx=(3, 6), pady=5)
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(2, weight=1)
        self._selected_label = ctk.StringVar(value="Select a video on the left to begin")
        ctk.CTkLabel(right, textvariable=self._selected_label, anchor="w",
                     font=ctk.CTkFont(size=14, weight="bold"), wraplength=650,
                     justify="left").grid(row=0, column=0, sticky="ew", padx=10, pady=(7, 1))
        self._save_status_var = ctk.StringVar(value="Select a video to edit its metadata.")
        self._save_status_label = ctk.CTkLabel(right, textvariable=self._save_status_var,
            justify="left", anchor="w", wraplength=700, text_color="gray75")
        self._save_status_label.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 2))
        self._tabs = ctk.CTkTabview(right)
        self._tabs.grid(row=2, column=0, sticky="nsew", padx=6, pady=(0, 5))
        edit = self._tabs.add("Edit Metadata")
        ai = self._tabs.add("AI Draft (Optional)")
        settings_tab = self._tabs.add("YouTube Settings")
        settings_tab.grid_columnconfigure(0, weight=1)
        settings_tab.grid_rowconfigure(0, weight=1)
        settings = ctk.CTkScrollableFrame(settings_tab)
        settings.grid(row=0, column=0, sticky="nsew", padx=2, pady=2)
        self._tabs.set("Edit Metadata")

        # Manual editing needs NO AI and NO page scrolling.
        edit.grid_columnconfigure(0, weight=1)
        edit.grid_rowconfigure(3, weight=1, minsize=90)
        ctk.CTkLabel(edit, text="2. REVIEW OR EDIT — type your own title and description",
                     anchor="w", font=ctk.CTkFont(size=13, weight="bold")).grid(
                         row=0, column=0, sticky="ew", padx=7, pady=(3, 2))
        self._title = ctk.StringVar(value="")
        self._title_entry = ctk.CTkEntry(edit, textvariable=self._title,
                                         placeholder_text="Video title (maximum 100 characters)", height=34)
        self._title_entry.grid(row=1, column=0, sticky="ew", padx=7, pady=(1, 5))
        ctk.CTkLabel(edit, text="Description — edit or paste text directly below", anchor="w").grid(
            row=2, column=0, sticky="ew", padx=7)
        self._description = ctk.CTkTextbox(edit, wrap="word", height=170)
        self._description.grid(row=3, column=0, sticky="nsew", padx=7, pady=(2, 5))
        ctk.CTkLabel(edit, text="Tags (comma separated)", anchor="w").grid(
            row=4, column=0, sticky="ew", padx=7)
        self._tags = ctk.CTkTextbox(edit, wrap="word", height=45)
        self._tags.grid(row=5, column=0, sticky="ew", padx=7, pady=(2, 5))
        self._edit_hint_var = ctk.StringVar(value="Nothing is published until you choose Review & Save.")
        ctk.CTkLabel(edit, textvariable=self._edit_hint_var,
                     anchor="w", wraplength=550, text_color="gray75").grid(
                         row=6, column=0, sticky="ew", padx=7, pady=(1, 4))

        ai.grid_columnconfigure(0, weight=1)
        ai.grid_rowconfigure(2, weight=1)
        ctk.CTkLabel(ai, text="3. OPTIONAL — GENERATE A LOCAL AI DRAFT",
                     anchor="w", font=ctk.CTkFont(size=14, weight="bold")).grid(
                         row=0, column=0, sticky="ew", padx=7, pady=(2, 1))
        ctk.CTkLabel(ai, text="Uses existing metadata plus your notes. AI cannot see the video or publish anything.",
                     wraplength=550, justify="left", anchor="w").grid(
                         row=1, column=0, sticky="ew", padx=7, pady=(0, 2))
        # Optional long inputs have their own VISIBLE scrollbar; Generate is fixed.
        # At short Windows heights the user can still always initiate a draft.
        ai_inputs = ctk.CTkScrollableFrame(ai, label_text="Optional facts and prompt instructions")
        ai_inputs.grid(row=2, column=0, sticky="nsew", padx=7, pady=(1, 2))
        ai_inputs.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(ai_inputs, text="Factual notes — what you actually saw or experienced",
                     anchor="w").grid(row=0, column=0, sticky="ew", padx=3)
        self._notes = ctk.CTkTextbox(ai_inputs, height=80, wrap="word")
        self._notes.grid(row=1, column=0, sticky="ew", padx=3, pady=(2, 4))
        ctk.CTkLabel(ai_inputs, text="Optional style/prompt instructions (Settings Voice Style also applies)",
                     anchor="w").grid(row=2, column=0, sticky="ew", padx=3)
        self._ai_instructions = ctk.CTkTextbox(ai_inputs, height=80, wrap="word")
        self._ai_instructions.grid(row=3, column=0, sticky="ew", padx=3, pady=(2, 4))
        self._preview_button = ctk.CTkButton(ai,
            text="Preview Prompt (does not generate)",
            command=self._preview_ai_prompt, state="disabled")
        self._preview_button.grid(row=3, column=0, sticky="ew", padx=7, pady=(1, 2))
        self._rewrite_button = ctk.CTkButton(ai,
            text="Generate AI Draft — Review Before Saving", height=38,
            command=self._rewrite, state="disabled")
        self._rewrite_button.grid(row=4, column=0, sticky="ew", padx=7, pady=(1, 2))
        self._ai_status = ctk.StringVar(value="Select a video before generating a draft.")
        ctk.CTkLabel(ai, textvariable=self._ai_status, wraplength=550,
                     justify="left", anchor="w").grid(row=5, column=0, sticky="ew", padx=7, pady=(0, 1))

        settings.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(settings, text="YouTube publishing settings for the selected video",
                     font=ctk.CTkFont(size=14, weight="bold"), anchor="w").grid(
                         row=0, column=0, columnspan=2, sticky="ew", padx=10, pady=(10, 8))
        choices = [
            ("Visibility", "privacy", ["private", "unlisted", "public"]),
            ("Audience", "kids", ["not made for kids", "made for kids"]),
            ("Realistic altered / AI media", "synthetic", ["no disclosure", "disclose altered content"]),
            ("License", "license", ["youtube", "creativeCommon"]),
            ("Paid promotion / sponsorship", "paid", ["Not declared — leave unchanged",
                "No — no paid promotion", "Yes — paid promotion"]),
        ]
        self._settings = {}
        for i, (label, key, values) in enumerate(choices, start=1):
            ctk.CTkLabel(settings, text=label, anchor="w").grid(
                row=i, column=0, sticky="w", padx=10, pady=9)
            var = ctk.StringVar(value=values[0])
            ctk.CTkOptionMenu(settings, values=values, variable=var).grid(
                row=i, column=1, sticky="ew", padx=10, pady=9)
            self._settings[key] = var
        ctk.CTkLabel(settings,
            text="Review settings before saving. Paid promotion is a separate YouTube disclosure. "
                 "An undeclared selection is left unchanged, not interpreted as No.",
            wraplength=540, justify="left", anchor="w").grid(
                row=6, column=0, columnspan=2, sticky="ew", padx=10, pady=(12, 5))
        self._help = ctk.StringVar(value="Select a video. Existing metadata will load into Edit Metadata.")

    def _jump_to_edit(self):
        self._tabs.set("Edit Metadata")
        self.after(25, self._title_entry.focus_set)

    def _jump_to_ai(self):
        self._tabs.set("AI Draft (Optional)")
        self.after(25, self._notes.focus_set)

    def _preview_ai_prompt(self):
        """Shows what will be sent to the selected local LLM, without sending it."""
        if not self._loaded:
            messagebox.showinfo("Choose a YouTube video first",
                                "Step 1: Select a video to load its existing metadata.", parent=self)
            return
        try:
            inputs = self._ai_inputs()
            settings, prompt = self._prepare_ai_prompt(inputs)
            self._ai_preview_request = (inputs, settings, prompt)
        except Exception as exc:
            messagebox.showerror("Cannot preview prompt", str(exc), parent=self)
            return
        if self._ai_preview_dialog is not None and self._ai_preview_dialog.winfo_exists():
            self._ai_preview_dialog.destroy()
        preview = ctk.CTkToplevel(self)
        self._ai_preview_dialog = preview
        preview.title("Preview Local LLM Prompt — Nothing Sent")
        fit_dialog_to_screen(preview, width=780, height=560, min_width=320, min_height=260)
        preview.transient(self)
        preview.lift(self)
        preview.after(80, lambda: (preview.grab_set(), preview.focus_force()) if preview.winfo_exists() else None)
        preview.grid_rowconfigure(1, weight=1)
        preview.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(preview, text="This prompt will be sent ONLY if you click Generate AI Draft."
                     " It will not save to YouTube.").grid(row=0, column=0, sticky="ew", padx=10, pady=8)
        box = ctk.CTkTextbox(preview, wrap="word")
        box.grid(row=1, column=0, sticky="nsew", padx=10)
        box.insert("1.0", prompt)
        box.configure(state="disabled")
        ctk.CTkButton(preview, text="Close Preview", command=preview.destroy).grid(
            row=2, column=0, pady=8)

    def _make_actions(self):
        """Footer never scrolls; destructive action is not the primary action."""
        self.buttons_frame.grid_columnconfigure((0, 1, 2), weight=1)
        ctk.CTkLabel(self.buttons_frame,
            text="1 Select video   →   2 Edit Metadata OR 3 AI Draft   →   4 Review & Save",
            anchor="w", text_color="gray75").grid(
                row=0, column=0, columnspan=3, sticky="ew", padx=6, pady=(0, 2))
        self._save_button = ctk.CTkButton(self.buttons_frame,
            text="4. Review & Save to YouTube", command=self._save, state="disabled", height=35)
        self._save_button.grid(row=1, column=0, sticky="ew", padx=3, pady=3)
        self._watch_button = ctk.CTkButton(self.buttons_frame,
            text="Watch on YouTube", command=self._watch, state="disabled", height=35)
        self._watch_button.grid(row=1, column=1, sticky="ew", padx=3, pady=3)
        self._studio_button = ctk.CTkButton(self.buttons_frame,
            text="Open in YouTube Studio", command=self._studio, state="disabled", height=35)
        self._studio_button.grid(row=1, column=2, sticky="ew", padx=3, pady=3)
        self._stop_btn = ctk.CTkButton(self.buttons_frame, text="Stop Waiting", command=self._stop,
            state="disabled", fg_color="#565656", height=34)
        self._stop_btn.grid(row=2, column=0, sticky="ew", padx=3, pady=3)
        self._refresh_selected_button = ctk.CTkButton(self.buttons_frame,
            text="Refresh Selected Video", command=self._refresh_selected, state="disabled", height=34)
        self._refresh_selected_button.grid(row=2, column=1, sticky="ew", padx=3, pady=3)
        self._delete_button = ctk.CTkButton(self.buttons_frame,
            text="Delete Video Permanently…", fg_color="#85362F", hover_color="#AA3128",
            command=self._delete_video, state="disabled", height=34)
        self._delete_button.grid(row=2, column=2, sticky="ew", padx=3, pady=3)
        if self._compact_layout:
            self.buttons_frame.grid_columnconfigure(2, weight=0)
            for index, button in enumerate((self._save_button, self._stop_btn,
                    self._watch_button, self._studio_button,
                    self._refresh_selected_button, self._delete_button)):
                button.grid_configure(row=1 + index // 2, column=index % 2)

    def _ui(self, func):
        self.post_ui(func)

    def _set_busy(self, busy: bool, text: str = ""):
        self._busy = busy
        self._save_button.configure(state="normal" if (
            self._loaded and not busy and self._selected_video_id not in self._unknown_updates
        ) else "disabled")
        self._rewrite_button.configure(
            state="normal" if self._loaded and not busy and self._ai_request is None else "disabled")
        self._preview_button.configure(state="normal" if (self._loaded and not busy) else "disabled")
        for button in (self._delete_button, self._watch_button, self._refresh_selected_button):
            button.configure(state="normal" if (self._loaded and not busy) else "disabled")
        # Keep Studio available while a save/read-back is pending. No modal blocks it.
        self._studio_button.configure(state="normal" if self._loaded else "disabled")
        if hasattr(self, "_stop_btn"):
            cancellable = busy and self._operation in {"list", "fetch", "rewrite"}
            self._stop_btn.configure(state="normal" if cancellable else "disabled",
                fg_color="#C0392B" if cancellable else "#565656",
                text=("Stop Waiting" if cancellable else
                      "Cannot Stop Save/Delete" if busy else "Stop Waiting"))
        if text:
            self._help.set(text)
            self.set_status(text)
        if busy:
            self.show_progress()
        else:
            self.hide_progress()
            self._operation = None

    def _can_navigate(self):
        if not super()._can_navigate():
            return False
        if self._dirty():
            return messagebox.askyesno("Discard unsaved changes?",
                "Your changes have not been saved to YouTube. Leave without saving?", parent=self)
        return True

    def _clear_editor_fields(self):
        """Never display stale fields for a video that is not loaded/verified."""
        self._invalidate_ai_context()
        self._loaded = None
        self._initial_snapshot = None
        self._loaded_original = None
        self._title.set("")
        self._description.delete("1.0", "end")
        self._tags.delete("1.0", "end")
        # These notes are facts/instructions for THIS video only, never global Settings.
        self._notes.delete("1.0", "end")
        self._ai_instructions.delete("1.0", "end")
        self._ai_status.set("Select a video before generating a draft.")
        if hasattr(self, "_save_status_var"):
            self._save_status_var.set("Select a video to edit its metadata.")
            self._edit_hint_var.set("Nothing is published until you choose Review & Save.")

    def _read_budget(self, seconds):
        self._network_stop = threading.Event()
        return RequestBudget.start(seconds, self._network_stop)

    def _refresh_channel(self):
        if self._busy:
            return
        if self._dirty() and not messagebox.askyesno("Discard unsaved changes?",
                "Refresh reloads the video list. Discard your unsaved edits?", parent=self):
            return
        self._clear_editor_fields()
        self._videos = []
        self._cancel_requested = False
        self._operation = "list"
        self._fetch_serial += 1
        token = self._fetch_serial
        self._set_busy(True, "Authenticating and retrieving your own YouTube uploads…")
        self._list_status.set("Loading your channel videos. This may take time for large channels…")
        budget = self._read_budget(240)
        def worker():
            try:
                service = live.authenticate(budget=budget)
                cid = live.get_channel_id(service, budget=budget)
                videos = live.fetch_all_channel_videos(service, cid, budget=budget)
                def ready():
                    if self._cancel_requested or token != self._fetch_serial:
                        return
                    self._youtube = service
                    self._channel_id = cid
                    self._videos = videos
                    self._set_busy(False, "Use Up/Down to select and load videos; click or press Enter to review/edit.")
                    self._focus_list_on_ready = True
                    self._show_video_list()
                self._ui(ready)
            except BaseException as exc:
                self._ui(lambda error=str(exc): self._error("Cannot load YouTube videos", error or "Authentication failed; check YouTube account permissions.") if token == self._fetch_serial else None)
        threading.Thread(target=worker, daemon=True).start()

    def _show_video_list(self, *, focus_selected=False):
        if not hasattr(self, "_list"):
            return
        from cot_core.live_video_list import filter_and_sort_videos
        focused = self.focus_get()
        list_had_focus = focused is not None and str(focused).startswith(str(self._list) + ".")
        for widget in self._list.winfo_children():
            widget.destroy()
        visible = filter_and_sort_videos(self._videos, self._query.get(), self._sort.get())
        self._visible_videos = visible
        self._video_row_widgets = {}
        self._list_status.set(f"{len(visible)} matching / {len(self._videos)} videos — "
            "all results shown. Use search or Sort by; Up/Down selects videos outside text fields.")
        first_button, selected_button = None, None
        for i, item in enumerate(visible):
            selected = item.get("youtube_id") == self._selected_video_id
            row = ctk.CTkFrame(self._list, corner_radius=5, border_width=1,
                border_color=("#32759F", "#497394") if selected else ("#B9C3CC", "#555555"),
                fg_color=("#245C86", "#245C86") if selected else
                    (("#F3F5F7", "#292929") if i % 2 == 0 else ("#E7EDF2", "#343434")))
            row.grid(row=i, column=0, sticky="ew", padx=4, pady=(3, 4))
            row.grid_columnconfigure(0, weight=1)
            full_title = item.get("title") or "(Untitled)"
            label = ctk.CTkLabel(row, text=full_title, anchor="w", justify="left",
                wraplength=max(160, min(355, int(self.winfo_width() * 0.34) - 115)),
                font=ctk.CTkFont(size=12, weight="bold" if selected else "normal"),
                text_color="white" if selected else ("#18212F", "#E5E7EB"))
            label.grid(row=0, column=0, sticky="ew", padx=(9, 3), pady=(6, 1))
            label.bind("<Button-1>", lambda event, obj=item: self._select(obj))
            saved = self._save_states.get(item.get("youtube_id"), ("", ""))[0]
            info_text = f"{item.get('privacy', '?')}  ·  {item.get('published_at', '')}"
            if saved:
                info_text += f"  ·  {saved}"
            info = ctk.CTkLabel(row, text=info_text, anchor="w", justify="left",
                                text_color="white" if selected else ("#475569", "#A3ADB8"))
            info.grid(row=1, column=0, sticky="ew", padx=(9, 3), pady=(0, 6))
            info.bind("<Button-1>", lambda event, obj=item: self._select(obj))
            button = ctk.CTkButton(row, text="Selected" if selected else "Select",
                width=72, command=lambda obj=item: self._select(obj))
            button.grid(row=0, column=1, rowspan=2, sticky="e", padx=(1, 6), pady=4)
            self._video_row_widgets[item.get("youtube_id")] = (row, label, info, button)
            if first_button is None:
                first_button = button
            if selected:
                selected_button = button
        if focus_selected or list_had_focus or self._focus_list_on_ready:
            button = selected_button or first_button
            if button is not None:
                self.after_idle(self._focus_video_button, button)
            self._focus_list_on_ready = False

    def _focus_video_button(self, button):
        if button.winfo_exists():
            button.focus_set()
            scroll_into_view(button)

    def _update_video_row(self, video_id, data=None):
        """Update one visible row without destroying the list or resetting scroll."""
        widgets = self._video_row_widgets.get(video_id)
        if not widgets:
            return
        row, title, info, button = widgets
        if data is not None:
            for item in self._videos:
                if item.get("youtube_id") == video_id:
                    item.update({k: data[k] for k in ("title", "privacy", "published_at") if k in data})
                    break
        item = next((v for v in self._videos if v.get("youtube_id") == video_id), None)
        if item is None:
            return
        selected = video_id == self._selected_video_id
        index = next((i for i, obj in enumerate(self._visible_videos)
                      if obj.get("youtube_id") == video_id), 0)
        row.configure(fg_color=("#245C86", "#245C86") if selected else
                      (("#F3F5F7", "#292929") if index % 2 == 0 else ("#E7EDF2", "#343434")),
                      border_color=("#32759F", "#497394") if selected else ("#B9C3CC", "#555555"))
        title.configure(text=item.get("title") or "(Untitled)",
                        font=ctk.CTkFont(size=12, weight="bold" if selected else "normal"),
                        text_color="white" if selected else ("#18212F", "#E5E7EB"))
        state = self._save_states.get(video_id, ("", ""))[0]
        info_text = f"{item.get('privacy', '?')}  ·  {item.get('published_at', '')}"
        if state:
            info_text += f"  ·  {state}"
        info.configure(text=info_text, text_color="white" if selected else ("#475569", "#A3ADB8"))
        button.configure(text="Selected" if selected else "Select")

    def _navigate_videos(self, event, direction: int):
        """Up/Down selects an adjacent video except while editing a text field."""
        widget = getattr(event, "widget", None)
        # Native children of CTkEntry/CTkTextbox are tk.Entry/tk.Text.
        klass = str(widget.winfo_class()).lower() if widget is not None else ""
        if any(token in klass for token in ("entry", "text", "spinbox", "combobox")):
            return None  # preserve caret behavior and accessibility
        if self._busy or not self._visible_videos:
            return None
        positions = [v.get("youtube_id", "") for v in self._visible_videos]
        try:
            at = positions.index(self._selected_video_id)
        except ValueError:
            at = -1 if direction > 0 else len(positions)
        next_index = max(0, min(len(positions)-1, at + direction))
        next_video = self._visible_videos[next_index]
        if next_video.get("youtube_id") != self._selected_video_id:
            self._select(next_video)
            # Canceling the unsaved-edits confirmation retains the old item.
            if self._selected_video_id == next_video.get("youtube_id"):
                widgets = self._video_row_widgets.get(self._selected_video_id)
                if widgets:
                    self._focus_video_button(widgets[-1])
        return "break"

    def _dirty(self):
        if not self._loaded or self._initial_snapshot is None:
            return False
        return (self._title.get(), self._description.get("1.0", "end-1c"),
                self._tags.get("1.0", "end-1c"),
                tuple((k, var.get()) for k, var in self._settings.items())) != self._initial_snapshot

    def _select(self, video):
        if self._busy or self._youtube is None:
            return
        if video.get("youtube_id") == self._selected_video_id and self._loaded is not None:
            return
        if self._dirty() and not messagebox.askyesno("Discard unsaved edits?",
                "You changed this video's fields but have not saved them to YouTube. Discard changes and view another video?", parent=self):
            return
        previous_id = self._selected_video_id
        self._selected_video_id = video.get("youtube_id", "")
        self._update_video_row(previous_id)
        self._update_video_row(self._selected_video_id)
        self._fetch_serial += 1
        token = self._fetch_serial
        self._clear_editor_fields()
        self._cancel_requested = False
        self._operation = "fetch"
        self._selected_label.set("Loading: " + video.get("title", ""))
        self._save_status_var.set("Loading current YouTube metadata…")
        self._set_busy(True, "Fetching the latest metadata from YouTube…")
        budget = self._read_budget(90)
        def worker():
            try:
                data = live.get_live_video_metadata(self._youtube, video["youtube_id"], budget=budget)
                if not data:
                    raise RuntimeError("YouTube returned no editable metadata for this video.")
                self._ui(lambda: self._fill(data) if token == self._fetch_serial and not self._cancel_requested else None)
            except BaseException as exc:
                self._ui(lambda err=str(exc): self._error("Cannot fetch video metadata", err or "YouTube metadata request exited.") if token == self._fetch_serial else None)
        threading.Thread(target=worker, daemon=True).start()

    def _fill(self, data):
        self._loaded = data
        self._loaded_original = dict(data)
        self._selected_label.set(f"Editing: {data.get('title', '')} | https://youtu.be/{data['youtube_id']}")
        self._title.set(data.get("title", ""))
        self._description.delete("1.0", "end")
        self._description.insert("1.0", data.get("description", ""))
        self._tags.delete("1.0", "end")
        self._tags.insert("1.0", data.get("tags", ""))
        self._settings["privacy"].set(data.get("privacy", "private"))
        self._settings["kids"].set("made for kids" if data.get("made_for_kids") else "not made for kids")
        self._settings["synthetic"].set("disclose altered content" if data.get("contains_synthetic_media") else "no disclosure")
        self._settings["license"].set(data.get("license", "youtube"))
        paid = data.get("paid_promotion")
        self._settings["paid"].set("Not declared — leave unchanged" if paid is None
            else ("Yes — paid promotion" if paid else "No — no paid promotion"))
        for row in self._videos:
            if row.get("youtube_id") == data.get("youtube_id"):
                row["title"] = data.get("title", row.get("title", ""))
                row["privacy"] = data.get("privacy", row.get("privacy", ""))
        self._update_video_row(data.get("youtube_id"), data)
        state = self._save_states.get(data.get("youtube_id"))
        self._save_status_var.set(state[1] if state else "Ready to edit — no unsaved YouTube changes.")
        self._edit_hint_var.set("Nothing is published until you choose Review & Save.")
        self._initial_snapshot = (self._title.get(), self._description.get("1.0", "end-1c"),
            self._tags.get("1.0", "end-1c"),
            tuple((k, var.get()) for k, var in self._settings.items()))
        self._set_busy(False, "Title and description are ready for manual editing. Optional AI notes and prompt are below; "
                      "nothing is saved until Review & Save is confirmed.")
        # Reveal editable metadata without stealing focus from the selected
        # video-list button: Up/Down must continue to browse videos.
        self._tabs.set("Edit Metadata")

    def _current_fields(self):
        from cot_core.metadata_validation import validate_metadata_fields
        return validate_metadata_fields(self._title.get(),
            self._description.get("1.0", "end-1c"),
            self._tags.get("1.0", "end-1c"))

    def _desired_fields(self, title, desc, tags):
        return {"title": title, "description": desc, "tags": tags,
            "privacy": self._settings["privacy"].get(),
            "made_for_kids": self._settings["kids"].get() == "made for kids",
            "contains_synthetic_media": self._settings["synthetic"].get() == "disclose altered content",
            "license": self._settings["license"].get(),
            "paid_promotion": (None if self._settings["paid"].get().startswith("Not declared")
                 else self._settings["paid"].get().startswith("Yes"))}

    def _save(self):
        if self._busy or not self._loaded or self._selected_video_id in self._unknown_updates:
            return
        from cot_core.live_save_verification import changed_fields
        try:
            title, desc, tags = self._current_fields()
        except (TypeError, ValueError) as exc:
            messagebox.showerror("Invalid metadata", str(exc), parent=self)
            return
        video_id = self._loaded["youtube_id"]
        desired = self._desired_fields(title, desc, tags)
        original = self._loaded_original or self._loaded
        changed = changed_fields(original, desired)
        if not changed:
            messagebox.showinfo("No changes to save", "The selected video's metadata is unchanged.", parent=self)
            return
        fields_label = ", ".join(sorted(x.replace("_", " ") for x in changed))
        if not messagebox.askyesno("Save changes to live YouTube video?",
                f"Video: {title}\nID: {video_id}\nFields changed: {fields_label}\n\n"
                "These changes will update the existing online video. Continue?", parent=self):
            return
        self._cancel_requested = False
        self._operation = "save"
        self._save_changes[video_id] = set(changed)
        self._save_attempt_snapshot = (self._title.get(), self._description.get("1.0", "end-1c"),
            self._tags.get("1.0", "end-1c"),
            tuple((key, var.get()) for key, var in self._settings.items()))
        save_serial = self._fetch_serial
        self._set_busy(True, "Sending changed metadata to YouTube; checking returned values…")
        service = self._youtube
        channel_id = self._channel_id
        budget = RequestBudget.start(180)
        def worker():
            try:
                # Optional status settings are passed only when explicitly edited.
                ok = live.push_metadata_update(service, video_id, title, desc, tags,
                    privacy=desired["privacy"] if "privacy" in changed else None,
                    made_for_kids=desired["made_for_kids"] if "made_for_kids" in changed else None,
                    license=desired["license"] if "license" in changed else None,
                    contains_synthetic_media=(desired["contains_synthetic_media"]
                        if "contains_synthetic_media" in changed else None),
                    paid_promo=desired["paid_promotion"] if "paid_promotion" in changed else None,
                    raise_errors=True, changed=changed, expected=original,
                    expected_channel_id=channel_id, budget=budget)
            except IndeterminateYouTubeUpdate as exc:
                self._ui(lambda detail=str(exc): self._indeterminate_save(video_id, desired, detail))
                return
            except Exception as exc:
                from cot_core.logging_utils import log_exception
                log_exception(context="Live metadata: YouTube update request", exc=exc,
                              log_path=os.path.join(SCRIPTS_DIR, "launcher_log.txt"))
                self._ui(lambda err=str(exc): self._error("YouTube update failed", err or "YouTube rejected the request."))
                return
            if not ok:
                self._ui(lambda: self._error("YouTube update failed", "YouTube did not accept the update."))
                return
            self._ui(lambda: self._note_accepted(video_id) if save_serial == self._fetch_serial else None)
            # An accepted update is *not* a failed save merely because read-back
            # is delayed or YouTube normalizes an unrelated setting.
            from cot_core.live_save_verification import mismatched_fields
            fetched, mismatches, last_error = None, {}, ""
            for attempt in range(3):
                try:
                    candidate = live.get_live_video_metadata(service, video_id, budget=budget)
                    if candidate:
                        fetched = candidate
                        mismatches = mismatched_fields(candidate, desired, changed)
                        if not mismatches:
                            break
                    else:
                        last_error = "YouTube returned no video details."
                except Exception as exc:
                    last_error = str(exc)
                if attempt < 2:
                    time.sleep(0.7 * (attempt + 1))
            if fetched is not None and not mismatches:
                self._ui(lambda data=fetched: self._saved(data, desired)
                    if save_serial == self._fetch_serial else None)
            else:
                self._ui(lambda diff=mismatches, err=last_error: self._accepted_unverified(diff, err, desired)
                    if save_serial == self._fetch_serial else None)
        threading.Thread(target=worker, daemon=True).start()

    def _indeterminate_save(self, video_id, desired, detail):
        self._unknown_updates[video_id] = desired
        self._save_states[video_id] = ("Needs refresh", detail)
        self._save_status_var.set(detail)
        self._set_busy(False, detail)
        self.log(detail, "info")

    def _note_accepted(self, video_id):
        if video_id != self._selected_video_id:
            return
        self._save_status_var.set("YouTube accepted your update. Checking the saved fields… "
                                  "You may open YouTube Studio now.")
        self._save_status_label.configure(text_color=("#166534", "#90D8A4"))
        self._edit_hint_var.set("YouTube accepted the save; verification is in progress.")

    def _finish_save_state(self, desired, *, verified, detail):
        video_id = self._selected_video_id
        if not self._loaded or self._loaded.get("youtube_id") != video_id:
            return
        # The accepted fields are the new save baseline. Changes typed while the
        # request was in flight are still detected as unsaved edits, never erased.
        self._initial_snapshot = self._save_attempt_snapshot
        self._loaded_original = {**(self._loaded_original or self._loaded), **desired}
        self._loaded.update(desired)
        self._selected_label.set(f"Editing: {desired['title']} | https://youtu.be/{video_id}")
        for row in self._videos:
            if row.get("youtube_id") == video_id:
                row["title"], row["privacy"] = desired["title"], desired["privacy"]
        state = "Saved ✓" if verified else "Accepted • check"
        self._save_states[video_id] = (state, detail)
        self._save_status_var.set(detail)
        self._save_status_label.configure(text_color=("#166534", "#90D8A4") if verified else ("#854D0E", "#F1CE76"))
        self._edit_hint_var.set("Saved to YouTube." if verified else
            "YouTube accepted your changes. Use Refresh Selected Video to verify later; do not save twice.")
        self._set_busy(False, detail)
        self._update_video_row(video_id, desired)

    def _accepted_unverified(self, mismatches, last_error, desired):
        """No blocking modal: server accepted save, read-back may still be stale."""
        from cot_core.live_save_verification import format_mismatches
        reason = format_mismatches(mismatches) if mismatches else (last_error or "read-back unavailable")
        detail = ("YouTube accepted the save; verification pending for: " + reason +
                  ". You can open Studio or Refresh Selected Video without another save.")
        self._finish_save_state(desired, verified=False, detail=detail)
        self.log(detail, "info")

    def _saved(self, fetched, desired):
        video_id = fetched["youtube_id"]
        detail = "Saved and verified on YouTube — " + desired["title"]
        self._finish_save_state(desired, verified=True, detail=detail)
        self.log("YouTube update verified: https://youtu.be/" + video_id, "success")

    def _refresh_selected(self):
        """Re-fetch selected video's current metadata; never save implicitly."""
        if self._busy or not self._loaded:
            return
        if self._dirty() and not messagebox.askyesno("Discard unsaved edits?",
                "Refreshing will replace your unsaved fields with YouTube's current values. Continue?", parent=self):
            return
        self._invalidate_ai_context()
        video_id = self._selected_video_id
        expected = dict(self._loaded_original or self._loaded)
        self._operation = "fetch"
        self._fetch_serial += 1
        token = self._fetch_serial
        self._set_busy(True, "Refreshing current metadata from YouTube; nothing is being saved…")
        budget = self._read_budget(90)
        def worker():
            try:
                data = live.get_live_video_metadata(self._youtube, video_id, budget=budget)
                if not data:
                    raise RuntimeError("YouTube returned no metadata; retry Refresh in a moment.")
                def ready():
                    if token != self._fetch_serial:
                        return
                    from cot_core.live_save_verification import mismatched_fields
                    fields = self._save_changes.get(video_id, set())
                    intended = self._unknown_updates.pop(video_id, expected)
                    matches = not mismatched_fields(data, intended, fields)
                    if matches and video_id in self._save_states:
                        self._save_states[video_id] = ("Saved ✓", "Verified from YouTube on refresh.")
                    self._fill(data)
                    if matches and video_id in self._save_states:
                        self._save_status_label.configure(text_color=("#166534", "#90D8A4"))
                    elif video_id in self._save_states:
                        self._save_states[video_id] = ("Accepted • check", "YouTube's current metadata differs. Check the fields before saving again.")
                        self._save_status_var.set(self._save_states[video_id][1])
                        self._save_status_label.configure(text_color=("#854D0E", "#F1CE76"))
                        self._update_video_row(video_id, data)
                self._ui(ready)
            except Exception as exc:
                self._ui(lambda err=str(exc): self._error("Cannot refresh selected video", err)
                    if token == self._fetch_serial else None)
        threading.Thread(target=worker, daemon=True).start()

    def _ai_inputs(self):
        return (self._selected_video_id, self._current_fields(), self._notes.get("1.0", "end-1c"),
                self._ai_instructions.get("1.0", "end-1c"))

    def _prepare_ai_prompt(self, inputs):
        from cot_core.live_rewrite import build_rewrite_prompt, get_metadata_llm_settings
        _, (title, desc, tags), notes, instructions = inputs
        settings = get_metadata_llm_settings()
        prompt = build_rewrite_prompt(title, desc, tags, notes, instructions=instructions,
            voice_style=settings.voice_style, examples_block=settings.examples_block)
        return settings, prompt

    def _invalidate_ai_context(self):
        self._ai_preview_request = None
        if self._ai_preview_dialog is not None:
            if self._ai_preview_dialog.winfo_exists():
                self._ai_preview_dialog.destroy()
            self._ai_preview_dialog = None
        if self._ai_request is not None:
            self._ai_request.cancel()

    def _rewrite(self):
        if self._busy or not self._loaded or self._ai_request is not None:
            return
        from cot_core.live_rewrite import request_metadata_draft
        from cot_core.local_llm import ChatCancellation, LocalLLMCancelled
        from cot_core.metadata_llm_settings import require_metadata_llm
        try:
            inputs = self._ai_inputs()
            preview = self._ai_preview_request
            if preview is not None and preview[0] == inputs:
                _, settings, prompt = preview
            else:
                settings, prompt = self._prepare_ai_prompt(inputs)
            require_metadata_llm(settings)
        except (ValueError, RuntimeError) as exc:
            self._ai_status.set(f"Cannot start AI generation: {exc}")
            messagebox.showerror("Cannot start AI draft", str(exc), parent=self)
            return
        self._cancel_requested = False
        self._operation = "rewrite"
        self._fetch_serial += 1
        token = self._fetch_serial
        cancellation = ChatCancellation()
        self._ai_request = cancellation
        self._ai_status.set("Generating a draft with the configured local model… No YouTube changes yet.")
        self._set_busy(True, "Using the Settings voice/style, your AI instructions and factual notes "
                       "to request a local draft. Nothing saves automatically…")
        def worker():
            try:
                result = request_metadata_draft(settings, prompt, cancellation=cancellation)
                self._ui(lambda: self._finish_ai_request(cancellation, token, inputs, result))
            except LocalLLMCancelled:
                self._ui(lambda: self._finish_ai_request(cancellation, token, inputs))
            except Exception as exc:
                self._ui(lambda error=str(exc): self._finish_ai_request(
                    cancellation, token, inputs, error=error))
        threading.Thread(target=worker, daemon=True).start()

    def _finish_ai_request(self, cancellation, token, inputs, result=None, error=None):
        if self._ai_request is not cancellation:
            return
        self._ai_request = None
        if token != self._fetch_serial or cancellation.cancelled or inputs[0] != self._selected_video_id:
            if not self._busy and self._loaded:
                self._rewrite_button.configure(state="normal")
            return
        if error is not None:
            self._error("Local LLM rewrite failed",
                f"{error}\n\nYour existing metadata is unchanged.")
            return
        self._apply_ai(result, inputs)

    def _apply_ai(self, result, inputs=None):
        if self._cancel_requested or not self._loaded:
            return
        self._set_busy(False)
        self._ai_status.set("Draft generated. Review it before copying to the editor.")
        edited = inputs is not None and inputs != self._ai_inputs()
        detail = ("You edited metadata or prompt inputs while the model was working. " if edited else "")
        if not messagebox.askyesno("Apply AI suggestion to unsaved fields?",
                detail + "This replaces only the editor text. Choose Review & Save when ready to apply it to YouTube.",
                parent=self):
            self._ai_status.set("AI suggestion discarded. Your current edits are unchanged.")
            return
        if inputs is not None and inputs[0] != self._selected_video_id:
            return
        title, desc, tags = result
        self._title.set(title)
        self._description.delete("1.0", "end")
        self._description.insert("1.0", desc)
        self._tags.delete("1.0", "end")
        self._tags.insert("1.0", tags)
        self._ai_status.set("AI draft copied to the editor, NOT saved to YouTube.")
        self._help.set("AI draft is in Edit Metadata. Check every field, then Review & Save if approved.")
        self._jump_to_edit()

    def _stop(self):
        if self._operation not in {"list", "fetch", "rewrite"} or not self._busy:
            return
        stopping_ai = self._operation == "rewrite"
        if stopping_ai:
            self._invalidate_ai_context()
            self._ai_status.set("Stopped waiting for the local model. Your metadata is unchanged.")
        else:
            self._network_stop.set()
        self._cancel_requested = True
        self._fetch_serial += 1
        self._operation = None
        self._set_busy(False, "Stopped waiting for the local model. Your metadata is unchanged."
                       if stopping_ai else
                       "Stopped waiting. The active YouTube request may finish in the background.")

    def _center_modal(self, dialog, width: int, height: int):
        """Position an accessible confirmation above this editor on normal displays."""
        self.update_idletasks()
        fit_dialog_to_screen(dialog, width=width, height=height, margin_x=50, margin_y=90)
        dialog.update_idletasks()
        width, height = dialog.winfo_width(), dialog.winfo_height()
        x = self.winfo_rootx() + (self.winfo_width() - width) // 2
        y = self.winfo_rooty() + (self.winfo_height() - height) // 2
        dialog.geometry(f"{x:+d}{y:+d}")

    def _readable_delete_warning(self, *, title: str, video_id: str, final: bool = False) -> bool:
        """Readable deletion warning with a fixed cancel/continue row.

        Content scrolls instead of hiding the Cancel button at Windows 150/200%
        scaling. No preselected destructive action or keyboard shortcut.
        """
        response = {"approved": False}
        dialog = ctk.CTkToplevel(self)
        dialog.title("FINAL WARNING — Permanent YouTube Deletion" if final else
                     "WARNING — Permanent YouTube Deletion")
        self._center_modal(dialog, 690, 420)
        dialog.transient(self)
        dialog.grid_columnconfigure(0, weight=1)
        dialog.grid_rowconfigure(0, weight=1)
        content = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        content.grid(row=0, column=0, sticky="nsew", padx=16, pady=(12, 5))
        content.grid_columnconfigure(0, weight=1)
        heading = ("FINAL CONFIRMATION: DELETE FROM YOUTUBE?" if final else
                   "WARNING: DELETE VIDEO PERMANENTLY?")
        ctk.CTkLabel(content, text=heading, text_color="#FF938C",
                     font=ctk.CTkFont(size=21, weight="bold"), anchor="w", wraplength=565,
                     justify="left").grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 14))
        ctk.CTkLabel(content, text=f"{title[:120]}\nYouTube video ID: {video_id}",
                     font=ctk.CTkFont(size=16, weight="bold"), anchor="w",
                     wraplength=565, justify="left").grid(
                         row=1, column=0, sticky="ew", padx=10, pady=8)
        ctk.CTkLabel(content, text=(
            "This action permanently removes this video from your YouTube channel AND playlists. "
            "It cannot be undone. Your original local MP4 is not affected."
            if not final else
            "You typed the matching video ID. Clicking DELETE VIDEO PERMANENTLY sends an irreversible "
            "delete request to YouTube. This is NOT removing a playlist entry."),
            font=ctk.CTkFont(size=16), anchor="w", justify="left", wraplength=565).grid(
                row=2, column=0, sticky="ew", padx=10, pady=(8, 12))
        actions = ctk.CTkFrame(dialog, fg_color="transparent")
        actions.grid(row=1, column=0, sticky="ew", padx=22, pady=(5, 16))
        actions.grid_columnconfigure((0, 1), weight=1)
        def cancel():
            dialog.destroy()
        def accept():
            response["approved"] = True
            dialog.destroy()
        ctk.CTkButton(actions, text="Cancel — Keep Video", command=cancel, height=46,
                      font=ctk.CTkFont(size=16)).grid(row=0, column=0, sticky="ew", padx=(0, 7))
        ctk.CTkButton(actions,
                      text="DELETE VIDEO PERMANENTLY" if final else "Continue to ID Check",
                      command=accept, fg_color="#8B3029", hover_color="#B33830",
                      height=46, font=ctk.CTkFont(size=16, weight="bold")).grid(
                          row=0, column=1, sticky="ew", padx=(7, 0))
        dialog.protocol("WM_DELETE_WINDOW", cancel)
        dialog.update_idletasks()
        bring_dialog_to_front(dialog, self)
        dialog.grab_set()
        dialog.focus_force()
        self.wait_window(dialog)
        return response["approved"]

    def _confirm_video_id(self, title: str, video_id: str):
        """Type exact ID in readable, DPI-scaled modal; Continue disabled until match."""
        result = {"typed": None}
        dialog = ctk.CTkToplevel(self)
        dialog.title("CONFIRM permanent YouTube deletion")
        self._center_modal(dialog, 690, 430)
        dialog.transient(self)
        dialog.grid_columnconfigure(0, weight=1)
        dialog.grid_rowconfigure(0, weight=1)
        content = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        content.grid(row=0, column=0, sticky="nsew", padx=16, pady=(12, 5))
        content.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(content, text="PERMANENTLY DELETE THIS VIDEO?",
                     text_color="#FF938C", font=ctk.CTkFont(size=20, weight="bold"),
                     anchor="w", wraplength=565, justify="left").grid(
                         row=0, column=0, sticky="ew", padx=10, pady=(10, 12))
        ctk.CTkLabel(content, text=f"Selected video: {title[:110]}",
                     font=ctk.CTkFont(size=16), anchor="w", wraplength=565,
                     justify="left").grid(row=1, column=0, sticky="ew", padx=10, pady=8)
        ctk.CTkLabel(content, text=f"Type the entire YouTube video ID shown below:  {video_id}",
                     font=ctk.CTkFont(size=16, weight="bold"), anchor="w", wraplength=565,
                     justify="left").grid(row=2, column=0, sticky="ew", padx=10, pady=(10, 8))
        typed = ctk.StringVar(value="")
        entry = ctk.CTkEntry(content, textvariable=typed, height=48,
                             font=ctk.CTkFont(size=18), placeholder_text="Type the video ID exactly")
        entry.grid(row=3, column=0, sticky="ew", padx=10, pady=6)
        ctk.CTkLabel(content, text="Cancel keeps the video. Deletion is irreversible on YouTube.",
                     font=ctk.CTkFont(size=16), anchor="w", wraplength=565,
                     justify="left", text_color="#E6A19D").grid(
                         row=4, column=0, sticky="ew", padx=10, pady=(8, 12))
        actions = ctk.CTkFrame(dialog, fg_color="transparent")
        actions.grid(row=1, column=0, sticky="ew", padx=22, pady=(5, 16))
        actions.grid_columnconfigure((0, 1), weight=1)
        def cancel():
            result["typed"] = None
            dialog.destroy()
        def accept():
            if typed.get().strip() != video_id:
                return
            result["typed"] = typed.get().strip()
            dialog.destroy()
        ctk.CTkButton(actions, text="Cancel — Keep Video", command=cancel, height=46,
                      font=ctk.CTkFont(size=16)).grid(row=0, column=0, sticky="ew", padx=(0, 6))
        confirm = ctk.CTkButton(actions, text="Continue to Final Confirmation", command=accept,
                      state="disabled", height=46, fg_color="#923B35",
                      font=ctk.CTkFont(size=16))
        confirm.grid(row=0, column=1, sticky="ew", padx=(6, 0))
        typed.trace_add("write", lambda *_: confirm.configure(
            state="normal" if typed.get().strip() == video_id else "disabled"))
        dialog.protocol("WM_DELETE_WINDOW", cancel)
        dialog.update_idletasks()
        bring_dialog_to_front(dialog, self)
        dialog.grab_set()
        entry.focus_set()
        self.wait_window(dialog)
        return result["typed"]

    def _delete_video(self):
        """Separate, intentionally difficult-to-trigger irreversible channel deletion."""
        if self._busy or not self._loaded or not self._youtube or not self._channel_id:
            return
        video_id = self._loaded["youtube_id"]
        title = self._loaded.get("title", "")
        if not self._readable_delete_warning(title=title, video_id=video_id):
            return
        typed = self._confirm_video_id(title, video_id)
        if typed is None:
            return
        if typed.strip() != video_id:
            messagebox.showerror("Deletion blocked", "Video ID did not match. Nothing was deleted.", parent=self)
            return
        if not self._readable_delete_warning(title=title, video_id=video_id, final=True):
            return
        self._cancel_requested = False
        self._operation = "delete"
        self._set_busy(True, "Sending permanent YouTube deletion request (cannot cancel after submission)…")
        service = self._youtube
        channel_id = self._channel_id
        def worker():
            try:
                if not live.delete_owned_video(service, video_id, channel_id):
                    raise RuntimeError("YouTube deletion was not acknowledged.")
                self._ui(lambda: self._deleted(video_id))
            except BaseException as exc:
                self._ui(lambda err=str(exc): self._error("YouTube deletion NOT confirmed", err or "Delete failed"))
        threading.Thread(target=worker, daemon=True).start()

    def _deleted(self, video_id):
        self._videos = [v for v in self._videos if v.get("youtube_id") != video_id]
        self._loaded = None
        self._selected_video_id = ""
        self._save_states = {}  # video id -> (human-readable state, detail)
        self._selected_label.set("No YouTube video selected")
        self._clear_editor_fields()
        self._show_video_list()
        self._set_busy(False, "YouTube accepted the permanent delete request. Reload the list to confirm propagation.")
        self.log("YouTube accepted permanent delete for video ID: " + video_id, "success")
        messagebox.showinfo("Permanent delete request accepted",
            "YouTube accepted deletion of video ID " + video_id + ".\n\n"
            "This does not delete your original local MP4. YouTube may take time to update its listings.",
            parent=self)

    def _watch(self):
        if self._loaded:
            webbrowser.open(f"https://www.youtube.com/watch?v={self._loaded['youtube_id']}")
        else:
            messagebox.showinfo("Choose a video", "Select a YouTube video first.", parent=self)

    def _studio(self):
        if self._loaded:
            webbrowser.open(f"https://studio.youtube.com/video/{self._loaded['youtube_id']}/edit")
        else:
            messagebox.showinfo("Select a video", "Choose a video from the list first.", parent=self)

    def _error(self, title, detail):
        if self._cancel_requested:
            return
        self._set_busy(False, detail)
        if hasattr(self, "_ai_status") and "LLM" in title:
            self._ai_status.set("AI draft failed. Existing title and description are unchanged.")
        self.log(f"{title}: {detail}", "error")
        messagebox.showerror(title, detail, parent=self)


if __name__ == "__main__":
    try:
        install_global_crash_handler(tool="view_edit_gui", out_dir=SCRIPTS_DIR,
                                     log_path=os.path.join(SCRIPTS_DIR, "launcher_log.txt"))
    except Exception:
        pass
    app = ViewEditGui()
    app.mainloop()
