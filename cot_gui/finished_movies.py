"""Discover finished movies and prepare their local metadata in one folder."""
from pathlib import Path
import queue
import threading
from tkinter import filedialog, messagebox

import customtkinter as ctk

from cot_core.file_lock import file_lock
from cot_core.metadata_validation import validate_metadata_fields
from cot_core.upload_identity import normal_path
from cot_core.upload_selection import draft_upload_statuses
from cot_core.window_geometry import fit_dialog_to_screen
from cot_gui.draft_review import _matching_row, _read_csv, _save_csv, create_manual_draft_row, open_draft_review
from cot_gui.cot_base_gui import bring_dialog_to_front


def choose_finished_folder(parent, initial=""):
    start = Path(initial) if initial else Path.home()
    return filedialog.askdirectory(
        parent=parent, title="Choose folder containing finished MP4s",
        initialdir=str(start if start.is_dir() else Path.home()), mustexist=True,
    )


def finished_mp4s(folder):
    return sorted(
        (str(path) for path in Path(folder).iterdir()
         if path.suffix.casefold() == ".mp4" and path.is_file()),
        key=str.casefold,
    )


def save_ai_draft(csv_path, movie, metadata):
    """Insert a pending draft if no one has saved this exact movie meanwhile."""
    title, description, tags = validate_metadata_fields(*metadata)
    with file_lock(normal_path(csv_path) + ".lock"):
        exists = Path(csv_path).is_file()
        fields, rows = _read_csv(csv_path, already_locked=True) if exists else ([], [])
        if _matching_row(rows, movie, None) is not None:
            return False
        row = create_manual_draft_row(movie)
        row.update(title=title, description=description, tags=tags, review_state="pending")
        fields.extend(key for key in row if key not in fields)
        _save_csv(csv_path, fields, [*rows, row])
    return True


def open_finished_movies(parent, *, folder, csv_path, get_upload_log, stage, on_change=None):
    if not csv_path:
        messagebox.showerror("Metadata location required", "Set the metadata CSV path in Settings.", parent=parent)
        return
    csv_path = str(Path(csv_path).absolute())
    win = ctk.CTkToplevel(parent)
    win.title("Batch Metadata for Finished MP4s")
    win.transient(parent)
    fit_dialog_to_screen(win, width=880, height=640, min_width=570, min_height=420)
    win.after(100, lambda: bring_dialog_to_front(win, parent))
    win.grid_columnconfigure(0, weight=1)
    win.grid_rowconfigure(2, weight=1)
    ctk.CTkLabel(win, text=folder, anchor="w", wraplength=510).grid(
        row=0, column=0, sticky="ew", padx=12, pady=6)
    summary = ctk.StringVar(value="")
    ctk.CTkLabel(win, textvariable=summary, anchor="w", wraplength=510).grid(
        row=1, column=0, sticky="ew", padx=12)
    listing = ctk.CTkScrollableFrame(win)
    listing.grid(row=2, column=0, sticky="nsew", padx=12, pady=8)
    listing.grid_columnconfigure(0, weight=1)
    footer = ctk.CTkFrame(win)
    footer.grid(row=4, column=0, sticky="ew", padx=12, pady=(0, 10))

    progress = ctk.CTkFrame(win)
    progress.grid(row=3, column=0, sticky="ew", padx=12, pady=(0, 8))
    progress.grid_columnconfigure(0, weight=1)
    progress.grid_remove()
    progress_text = ctk.StringVar(value="")
    ctk.CTkLabel(progress, textvariable=progress_text, anchor="w").grid(
        row=0, column=0, sticky="ew", padx=8)
    completed_bar = ctk.CTkProgressBar(progress, height=14)
    completed_bar.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 4))
    activity = ctk.CTkProgressBar(progress, mode="indeterminate", height=4)
    activity.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 6))

    events = queue.Queue()
    stop = threading.Event()
    running = False
    missing = []
    pending_review = []

    def refresh():
        nonlocal missing, pending_review
        for child in listing.winfo_children():
            child.destroy()
        missing = []
        pending_review = []
        try:
            movies = finished_mp4s(folder)
            statuses = draft_upload_statuses(csv_path, get_upload_log())
        except (OSError, ValueError, RuntimeError) as exc:
            summary.set(str(exc))
            generate.configure(state="disabled")
            return
        by_path = {normal_path(item["movie"]): item for item in statuses if item["movie"]}
        uploaded_count = 0
        for index, movie in enumerate(movies):
            item = by_path.get(normal_path(movie))
            if item is None:
                missing.append(movie)
            details = ctk.CTkFrame(listing, fg_color="transparent")
            details.grid(row=index, column=0, sticky="ew", padx=6, pady=4)
            filename = ctk.CTkLabel(details, text=Path(movie).name, anchor="w",
                                    justify="left", height=18, width=1, wraplength=250)
            filename.pack(fill="x")
            uploaded = bool(item and item.get("youtube_id"))
            if item and not uploaded and item["row"].get("review_state") == "pending":
                pending_review.append((movie, item))
            colors = {"text_color": ("#2E7D32", "#66BB6A")} if uploaded else (
                {"text_color": ("#B26A00", "#FFB74D")} if item and not item["ready"] else {})
            status = ctk.CTkLabel(details, text=("✔ " if uploaded else "") + (item["status"] if item else "Needs metadata"),
                                  anchor="w", justify="left", height=18, width=1, wraplength=250, **colors)
            status.pack(fill="x")
            uploaded_count += uploaded

            def resize_details(event, frame=details, labels=(filename, status)):
                wrap = max(40, int(frame._reverse_widget_scaling(event.width)) - 4)
                for label in labels:
                    if label.cget("wraplength") != wrap:
                        label.configure(wraplength=wrap)

            details.bind("<Configure>", resize_details, add="+")
            ctk.CTkButton(listing, text="Review / Edit" if item else "Author Metadata", width=130,
                          command=lambda path=movie, draft=item: edit(path, draft)).grid(
                              row=index, column=1, padx=4, pady=4)
            if item and item["ready"]:
                ctk.CTkButton(listing, text="Stage for Upload", width=130,
                              command=lambda path=movie: stage_movie(path)).grid(
                                  row=index, column=2, padx=4, pady=4)
        summary.set(f"{len(movies)} finished MP4s · {uploaded_count} already uploaded (green) · "
                    f"{len(movies) - uploaded_count} to do · {len(missing)} without metadata"
                    if movies else "No MP4 files found directly in this folder.")
        generate.configure(state="normal" if missing and not running else "disabled")
        review_btn.configure(state="normal" if pending_review and not running else "disabled",
                             text=f"Review Next Pending ({len(pending_review)})")

    def stage_movie(movie):
        if running:
            return
        try:
            if stage(movie):
                win.destroy()
        except Exception as exc:
            messagebox.showerror("Could not stage movie", str(exc), parent=win)

    def changed():
        refresh()
        if on_change is not None:
            on_change()

    def edit(movie, item, after_save=None):
        if running:
            return
        def saved(*_):
            changed()
            if after_save is not None:
                win.after(150, after_save)
        open_draft_review(win, movie=movie, source=(item["row"].get("source_folder") or None) if item else None,
                          csv_path=csv_path, fixed_movie=True, on_saved=saved)

    def review_next():
        """Walk through pending AI drafts; Decline / Cancel ends the walk."""
        if running or not win.winfo_exists():
            return
        if not pending_review:
            messagebox.showinfo("Review complete", "No AI drafts are waiting for review.", parent=win)
            return
        movie, item = pending_review[0]
        edit(movie, item, after_save=lambda: review_next() if pending_review else None)

    def run():
        nonlocal running
        if running or not missing:
            return
        from cot_core.local_draft_ai import build_local_metadata_prompt, get_metadata_llm_settings, require_metadata_llm
        from cot_core.live_rewrite import request_metadata_draft
        try:
            settings = get_metadata_llm_settings()
            require_metadata_llm(settings)
        except Exception as exc:
            messagebox.showerror("Local AI unavailable", str(exc), parent=win)
            return
        movies = missing.copy()
        running = True
        stop.clear()
        generate.configure(state="disabled")
        stop_button.configure(state="normal")
        progress.grid()
        completed_bar.set(0)
        progress_text.set(f"0 of {len(movies)} processed · Starting local AI…")
        activity.grid()
        activity.start()

        def worker():
            saved = skipped = 0
            failures = []
            for index, movie in enumerate(movies, 1):
                if stop.is_set():
                    break
                name = Path(movie).name
                events.put(("progress", (index - 1, len(movies), name)))
                try:
                    prompt = build_local_metadata_prompt(Path(movie).stem, settings=settings)
                    metadata = request_metadata_draft(settings, prompt)
                    if stop.is_set():
                        break
                    if save_ai_draft(csv_path, movie, metadata):
                        saved += 1
                    else:
                        skipped += 1
                except Exception as exc:
                    failures.append(f"{name} — {exc}")
                events.put(("progress", (index, len(movies), "")))
            remaining = len(movies) - saved - skipped - len(failures)
            events.put(("done", (saved, skipped, failures, remaining)))

        threading.Thread(target=worker, daemon=True).start()
        win.after(100, poll)

    def poll():
        nonlocal running
        while not events.empty():
            kind, value = events.get_nowait()
            if kind == "progress":
                processed, total, name = value
                completed_bar.set(processed / total)
                if not stop.is_set():
                    progress_text.set(f"{processed} of {total} processed · Waiting for local AI"
                                      if name else f"{processed} of {total} processed")
                    if name:
                        summary.set(f"Generating metadata for {name}")
                continue
            running = False
            stop_button.configure(state="disabled")
            changed()
            saved, skipped, failures, remaining = value
            processed = saved + skipped + len(failures)
            total = processed + remaining
            activity.stop()
            activity.grid_remove()
            completed_bar.set(processed / total)
            outcome = "Stopped" if remaining else "Finished"
            progress_text.set(f"{outcome} · {processed} of {total} processed · "
                              f"{saved} saved · {skipped} skipped · {len(failures)} failed")
            result = (f"{saved} AI drafts saved for review.\n{skipped} already saved.\n"
                      f"{len(failures)} failed.\n{remaining} unprocessed.")
            if failures:
                result += "\n\n" + "\n".join(failures)
            messagebox.showinfo("Batch metadata results", result, parent=win)
        if running:
            win.after(100, poll)

    def request_stop():
        stop.set()
        stop_button.configure(state="disabled")
        progress_text.set("Stopping after the current AI request…")

    def close():
        if running:
            request_stop()
        else:
            win.destroy()

    generate = ctk.CTkButton(footer, text="Generate AI Metadata for Missing Drafts", command=run)
    generate.pack(side="left", padx=4, pady=5)
    review_btn = ctk.CTkButton(footer, text="Review Next Pending", command=review_next, width=140)
    review_btn.pack(side="left", padx=4)
    stop_button = ctk.CTkButton(footer, text="Stop", command=request_stop, state="disabled", width=65)
    stop_button.pack(side="left", padx=4)
    ctk.CTkButton(footer, text="Close", command=close, width=65).pack(side="right", padx=4)
    win.protocol("WM_DELETE_WINDOW", close)
    refresh()
    return win
