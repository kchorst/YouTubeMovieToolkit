"""Batch movie and metadata review: one explicit editable draft per trip."""
from __future__ import annotations
import json
import os
import threading
from tkinter import messagebox
from cot_gui.draft_review import _read_csv, open_draft_review, _play_movie
from cot_core.upload_selection import upload_movie, normalize_movie
from cot_core.window_geometry import fit_dialog_to_screen
from cot_gui.ui_dispatch import UiDispatch

try:
    import customtkinter as ctk
except ImportError:
    ctk = None


def batch_review_items(parent_folder: str, csv_path: str, output_dir: str = "") -> list[dict]:
    """Every media-bearing trip subfolder, even without a generated metadata row.

    Generated finished movies are inferred only by the toolkit's ``*_mixed*.mp4``
    naming convention. Raw source camera clips are never offered as finished movies.
    """
    if not os.path.isdir(parent_folder):
        raise ValueError("Choose the parent folder containing your trip folders.")
    rows = _read_csv(csv_path)[1] if csv_path and os.path.isfile(csv_path) else []
    candidates = {}
    for row in rows:
        name = str(row.get("folder_name", "") or "").strip()
        if name and name.casefold() not in candidates:
            candidates[name.casefold()] = row
    media_exts = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".heif", ".heic",
                  ".mp4", ".mov", ".m4v", ".avi", ".mkv"}
    result = []
    for name in sorted(os.listdir(parent_folder), key=str.casefold):
        if name.startswith(".") or name.casefold() in {"exclude", "excluded", "output", "outputs", "tmp", "temp"}:
            continue
        source = os.path.join(parent_folder, name)
        if not os.path.isdir(source) or os.path.islink(source):
            continue
        if output_dir and os.path.abspath(source) == os.path.abspath(output_dir):
            continue
        has_media = any(os.path.isfile(os.path.join(source, f)) and os.path.splitext(f)[1].lower() in media_exts
                        for f in os.listdir(source))
        if not has_media and name.casefold() not in candidates:
            continue
        row = candidates.get(name.casefold(), {})
        movie = upload_movie(row)
        if not movie:
            # Prefer recent *finished* renders, never original VID_*.mp4 camera files.
            found = []
            for root in (source, output_dir):
                if not root or not os.path.isdir(root):
                    continue
                for file in os.listdir(root):
                    stem, ext = os.path.splitext(file)
                    if ext.lower() == ".mp4" and stem.lower().startswith(name.lower() + "_mixed"):
                        path = os.path.join(root, file)
                        if os.path.isfile(path):
                            found.append(path)
            if found:
                movie = max(found, key=lambda p: os.stat(p).st_mtime)
        result.append({"folder": name, "source": source, "movie": movie,
                       "title": row.get("title", "") or ""})
    return result


def open_batch_review(parent, *, root: str, csv_path: str, output_dir: str = ""):
    if ctk is None:
        raise RuntimeError("CustomTkinter is required for batch review")
    if not csv_path:
        raise ValueError("Set your metadata CSV path in Settings first to save drafts.")
    win = ctk.CTkToplevel(parent)
    win.title("Review Batch Movies & Metadata")
    fit_dialog_to_screen(win, width=980, height=650, min_width=700, min_height=420)
    win.grid_columnconfigure(0, weight=1)
    win.grid_rowconfigure(2, weight=1)
    ctk.CTkLabel(win, text="Review your backlog one trip at a time; no videos are uploaded automatically.",
                 anchor="w").grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 4))
    ctk.CTkLabel(win, text="Backlog parent: " + root, anchor="w", wraplength=900).grid(
        row=1, column=0, sticky="ew", padx=14)
    scroll = ctk.CTkScrollableFrame(win)
    scroll.grid(row=2, column=0, sticky="nsew", padx=14, pady=8)
    scroll.grid_columnconfigure(0, weight=1)
    chosen = {}
    summary = ctk.StringVar(value="")

    def refresh():
        previous = {p for p, var in chosen.items() if var.get()}
        chosen.clear()
        for widget in scroll.winfo_children():
            widget.destroy()
        items = batch_review_items(root, csv_path, output_dir)
        summary.set(f"{len(items)} trip draft(s). Review / Edit each, then check movies to upload.")
        for index, item in enumerate(items):
            frame = ctk.CTkFrame(scroll)
            frame.grid(row=index, column=0, sticky="ew", padx=5, pady=4)
            frame.grid_columnconfigure(0, weight=1)
            movie = item["movie"]
            is_movie_ready = bool(movie and item["title"])
            var = ctk.BooleanVar(value=bool(movie in previous and is_movie_ready))
            if movie:
                chosen[movie] = var
            label = f'{item["folder"]} | {os.path.basename(movie) if movie else "No MP4 yet"} | {item["title"][:45] or "No title"}'
            ctk.CTkCheckBox(frame, text=label, variable=var, state="normal" if is_movie_ready else "disabled").grid(
                row=0, column=0, sticky="w", padx=8, pady=6)
            if movie:
                ctk.CTkButton(frame, text="Play", width=65,
                              command=lambda p=movie: _play_movie(p)).grid(row=0, column=1, padx=4)
            ctk.CTkButton(frame, text="Review / Edit", width=110,
                          command=lambda i=item: open_draft_review(
                              win, movie=i["movie"] or None, source=i["source"], csv_path=csv_path,
                              on_saved=lambda *_: refresh(),
                          )).grid(row=0, column=2, padx=6)

    def next_upload():
        selected = [movie for movie, var in chosen.items() if var.get()]
        if not selected:
            messagebox.showinfo("Select a movie", "Check one or more reviewed movies before continuing.", parent=win)
            return
        try:
            from cot_gui.cot_base_gui import handoff_to_next
            handoff_to_next(win, "upload_gui.py", project_path=root,
                            upload_selection=selected, on_ready=parent.destroy)
        except Exception as exc:
            messagebox.showerror("Upload handoff failed", str(exc), parent=win)

    bar = ctk.CTkFrame(win)
    bar.grid(row=3, column=0, sticky="ew", padx=14, pady=8)
    bar.grid_columnconfigure((0, 1, 2), weight=1)
    ctk.CTkLabel(bar, textvariable=summary, anchor="w").grid(row=0, column=0,
        columnspan=3, sticky="ew", padx=8, pady=3)
    ctk.CTkButton(bar, text="Next: Upload Selected", command=next_upload).grid(
        row=1, column=0, sticky="ew", padx=5, pady=5)
    ctk.CTkButton(bar, text="Refresh", command=refresh,
        fg_color="transparent", border_width=1).grid(row=1, column=1, sticky="ew", padx=5, pady=5)
    ctk.CTkButton(bar, text="Close", command=win.destroy,
        fg_color="gray").grid(row=1, column=2, sticky="ew", padx=5, pady=5)
    refresh()
    win.lift()
    return win


# v4.3.16: exact output/source registry path (no folder guessing).
def open_completed_batch_review(parent, registry):
    if registry is None or not registry.completed:
        raise ValueError('No completed batch movies to review')
    window = ctk.CTkToplevel(parent)
    window.title('Batch Review — Match Each Movie to Its Metadata')
    width, _ = fit_dialog_to_screen(window, width=860, height=590, min_width=690, min_height=390)
    dispatch = UiDispatch(window)
    window.transient(parent)
    window.lift()
    window.after(80, lambda: window.focus_force() if window.winfo_exists() else None)
    window.grid_columnconfigure(0, weight=1)
    window.grid_rowconfigure(2, weight=1)
    ctk.CTkLabel(window, text=f'{len(registry.completed)} completed movies — review and approve each separately',
                 font=ctk.CTkFont(size=15, weight='bold'), anchor='w').grid(row=0,column=0,sticky='ew',padx=15,pady=(14,4))
    ctk.CTkLabel(window,
        text='Each movie uses its OWN source folder. Saving metadata does not upload anything. '
             'To generate AI drafts for a whole folder of finished MP4s, use Local Metadata → Batch Metadata for Finished MP4s.',
        anchor='w', wraplength=max(120, width - 35)).grid(row=1,column=0,sticky='ew',padx=15,pady=(0,6))
    list_panel = ctk.CTkScrollableFrame(window)
    list_panel.grid(row=2,column=0,sticky='nsew',padx=12,pady=6)
    list_panel.grid_columnconfigure(0, weight=1)
    status = ctk.StringVar(value='Review the movies, save metadata, and approve the movies to upload.')
    row_controls = []
    for i, item in enumerate(registry.completed):
        frame = ctk.CTkFrame(list_panel)
        frame.grid(row=i,column=0,sticky='ew',padx=5,pady=5)
        frame.grid_columnconfigure(0,weight=1)
        ctk.CTkLabel(frame, text=os.path.basename(item.source), font=ctk.CTkFont(weight='bold'),
                     anchor='w').grid(row=0,column=0,sticky='ew',padx=10,pady=(7,0))
        details = f'Source: {item.source}\nMovie: {item.movie}'
        if item.skipped_files:
            details += f'\nMedia skipped: {len(item.skipped_files)}. See the batch log for filenames.'
        ctk.CTkLabel(frame,text=details,
                     justify='left',anchor='w',wraplength=max(120, width - 245)).grid(row=1,column=0,sticky='ew',padx=10,pady=3)
        checked = ctk.BooleanVar(value=item.approved)
        def change(index=i, var=checked):
            try:
                registry.approve(index, bool(var.get()))
                status.set(f'{os.path.basename(registry.selected(index).movie)}: '
                           + ('approved for upload review' if var.get() else 'approval cleared'))
            except ValueError as exc:
                var.set(False)
                status.set(str(exc))
        approve = ctk.CTkCheckBox(frame,text='Approve this movie for upload review',
                                  variable=checked, command=change)
        approve.grid(row=2,column=0,sticky='w',padx=10,pady=(0,9))
        row_controls.append(approve)
        def edit(index=i, var=checked):
            entry=registry.selected(index)
            def saved(movie, source):
                try:
                    registry.mark_saved(index, movie, confirmed_source=source)
                    var.set(False)
                    status.set(f'Metadata saved for {os.path.basename(movie)}. Review and approve this row.')
                except ValueError as exc:
                    status.set('ERROR: ' + str(exc))
            open_draft_review(window,movie=entry.movie,source=entry.source,on_saved=saved)
            status.set(f'Editing {os.path.basename(entry.movie)} — not uploaded')
        edit_button = ctk.CTkButton(frame,text='Review / Edit Metadata',command=edit)
        edit_button.grid(row=3 if width < 700 else 0, column=0 if width < 700 else 1,
                         rowspan=1 if width < 700 else 3, padx=12,pady=8,sticky='w')
        row_controls.append(edit_button)
    ctk.CTkLabel(window,textvariable=status,anchor='w',wraplength=max(120, width - 35)).grid(
        row=3,column=0,sticky='ew',padx=15,pady=6)
    footer=ctk.CTkFrame(window)
    footer.grid(row=4,column=0,sticky='ew',padx=12,pady=(0,12))
    footer.grid_columnconfigure(0,weight=1)
    def set_checking(checking):
        for control in [next_button, *row_controls]:
            control.configure(state="disabled" if checking else "normal")

    def next_upload():
        if getattr(parent, "_handoff_in_progress", False):
            return
        set_checking(True)
        status.set("Verifying that the approved movies have not changed…")

        def worker():
            try:
                selected = registry.approved_paths()
            except (OSError, ValueError) as exc:
                dispatch.post(finished, None, str(exc))
            else:
                dispatch.post(finished, selected, "")

        threading.Thread(target=worker, daemon=True).start()

    def finished(selected, error):
        set_checking(False)
        if error:
            status.set(error)
            return
        if not selected:
            status.set('No approved movies. Save metadata for a movie, then check Approve.')
            return
        status.set(f'Opening Upload review for {len(selected)} selected movie(s).')
        try:
            from cot_gui.cot_base_gui import handoff_to_next
            handoff_to_next(parent, 'upload_gui.py', upload_selection=selected)
        except Exception as exc:
            status.set('Could not open Upload: ' + str(exc))

    next_button = ctk.CTkButton(footer, text='Next: Review Approved Movies for Upload',
                               command=next_upload)
    next_button.grid(row=0,column=0,padx=8,pady=8,sticky='w')
    ctk.CTkButton(footer,text='Close Review',command=window.destroy,fg_color='transparent',border_width=1).grid(
        row=0,column=1,padx=8,pady=8)
    return window
