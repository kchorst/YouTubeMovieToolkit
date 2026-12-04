"""First-use-friendly, non-destructive include/exclude selection UI."""
from __future__ import annotations

import os
import tkinter as tk
from PIL import Image, ImageOps, ImageTk
from tkinter import messagebox

import customtkinter as ctk
from cot_core.media_selections import media_files, read_exclusions, set_exclusions, manifest_path
from cot_core.window_geometry import fit_dialog_to_screen
from cot_core.image_support import open_image, IMAGE_EXTENSIONS
from cot_gui.cot_base_gui import bring_dialog_to_front


def open_media_picker(parent, source: str, on_saved=None):
    """Select media to skip during compilation, never move or modify originals."""
    if not source or not os.path.isdir(source):
        raise FileNotFoundError("Choose an existing Source Folder containing photos/videos first.")
    source = os.path.abspath(source)
    files = media_files(source)
    original_exclusions = read_exclusions(source)
    excluded = set(original_exclusions)
    win = ctk.CTkToplevel(parent)
    win.title("Review / Exclude Photos and Videos")
    fit_dialog_to_screen(win, width=950, height=630)
    win.minsize(min(650, win.winfo_screenwidth()-40), min(430, win.winfo_screenheight()-70))
    ctk.CTkLabel(win, text=(
        "Every photo and video in the source folder is INCLUDED by default.\n"
        "Select unwanted items and click Exclude Selected, then Save Selections.\n"
        "Do NOT move anything into .cot: it is an automatically managed working folder.\n"
        "The original files remain where they are; this choice only affects Create Movie."
    ), justify="left", anchor="w", wraplength=900).pack(fill="x", padx=12, pady=(12, 4))
    ctk.CTkLabel(win, text=f"Source Folder: {source}", wraplength=900, anchor="w").pack(fill="x", padx=12, pady=(2, 4))
    ctk.CTkLabel(win, text=f"Selection file (created automatically): {manifest_path(source)}",
                 text_color="gray", wraplength=900, anchor="w").pack(fill="x", padx=12)
    frame = ctk.CTkFrame(win)
    frame.pack(fill="both", expand=True, padx=12, pady=8)
    scroll = tk.Scrollbar(frame)
    scroll.pack(side="right", fill="y")
    listing = tk.Listbox(frame, selectmode="extended", yscrollcommand=scroll.set,
                         font=("Consolas", 10))
    listing.pack(side="left", fill="both", expand=True)
    scroll.config(command=listing.yview)
    preview = ctk.CTkFrame(frame, width=310)
    preview.pack(side="right", fill="both", padx=8)
    preview.pack_propagate(False)
    ctk.CTkLabel(preview, text="Selected media preview", font=ctk.CTkFont(weight="bold")).pack(pady=8)
    preview_image = tk.Label(preview, text="Select a photo to see it", bg="#252525", fg="white",
                             wraplength=285, justify="center")
    preview_image.pack(fill="both", expand=True, padx=6, pady=4)
    preview_name = ctk.CTkLabel(preview, text="", wraplength=285)
    preview_name.pack(fill="x", padx=5)
    play_video = ctk.CTkButton(preview, text="Play Selected Video", state="disabled")
    play_video.pack(fill="x", padx=5, pady=8)

    def selected_file():
        selected = listing.curselection()
        return os.path.join(source, files[selected[0]]) if len(selected) == 1 else ""

    def play_selected_video():
        from cot_gui.draft_review import _play_movie
        movie = selected_file()
        if movie and os.path.splitext(movie)[1].lower() in {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm"}:
            try:
                # Play original camera clip with system player; never change it.
                if os.name == "nt": os.startfile(movie)
                else:
                    import subprocess, sys
                    subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", movie])
            except Exception as exc:
                messagebox.showerror("Cannot play clip", str(exc), parent=win)
    play_video.configure(command=play_selected_video)

    def show_preview(_event=None):
        path = selected_file()
        preview_image.configure(image="", text="Select exactly one item to preview")
        preview_image.image = None
        play_video.configure(state="disabled")
        if not path:
            preview_name.configure(text="")
            return
        preview_name.configure(text=os.path.relpath(path, source))
        if os.path.splitext(path)[1].lower() in IMAGE_EXTENSIONS:
            try:
                with open_image(path) as original:
                    photo = ImageOps.exif_transpose(original)
                    photo.thumbnail((285, 350), Image.Resampling.LANCZOS)
                    thumb = ImageTk.PhotoImage(photo.copy(), master=win)
                preview_image.image = thumb
                preview_image.configure(image=thumb, text="")
            except Exception as exc:
                preview_image.configure(text="Preview unavailable:\n" + str(exc)[:220])
        else:
            preview_image.configure(text="Video clip — use Play Selected Video to inspect")
            play_video.configure(state="normal")
    listing.bind("<<ListboxSelect>>", show_preview)

    count = ctk.StringVar()
    ctk.CTkLabel(win, textvariable=count, anchor="w").pack(fill="x", padx=12)

    def redraw(selection=()):
        listing.delete(0, tk.END)
        for file in files:
            state = "EXCLUDED" if file.replace('\\', '/').casefold() in excluded else "INCLUDED"
            listing.insert(tk.END, f"[{state:8}]  {file}")
        for index in selection:
            listing.selection_set(index)
        count.set(f"{len(files)} media files • {len(excluded)} excluded • {len(files) - len(excluded)} included. Ctrl/Shift-click for multiple selections.")

    redraw()
    actions = ctk.CTkFrame(win)
    actions.pack(fill="x", padx=12, pady=10)

    def change(exclude: bool):
        selection = listing.curselection()
        for index in selection:
            key = files[index].replace('\\', '/').casefold()
            if exclude:
                excluded.add(key)
            else:
                excluded.discard(key)
        redraw(selection)

    ctk.CTkButton(actions, text="Include Selected", command=lambda: change(False)).pack(side="left", padx=5)
    ctk.CTkButton(actions, text="Exclude Selected", command=lambda: change(True)).pack(side="left", padx=5)

    def save():
        try:
            selected = [f for f in files if f.replace('\\', '/').casefold() in excluded]
            set_exclusions(source, excluded, expected=original_exclusions)
        except Exception as exc:
            messagebox.showerror("Could not save exclusions", str(exc), parent=win)
            return
        messagebox.showinfo("Movie media choices saved",
                            f"{len(files) - len(selected)} included, {len(selected)} excluded.\n"
                            "Your original images and videos were not changed.\n\n"
                            f"Saved to:\n{manifest_path(source)}", parent=win)
        if on_saved is not None:
            on_saved(len(files), len(selected))
        close()

    def close():
        try:
            if win.grab_current() == win:
                win.grab_release()
        except Exception:
            pass
        win.destroy()

    ctk.CTkButton(actions, text="Save Selections", command=save).pack(side="right", padx=5)
    ctk.CTkButton(actions, text="Cancel", command=close, fg_color="gray").pack(side="right", padx=5)
    win.protocol("WM_DELETE_WINDOW", close)
    win.transient(parent)
    win.grab_set()
    win.after(100, lambda: bring_dialog_to_front(win, parent))
    return win


def open_batch_media_picker(parent, source_root: str, on_saved=None):
    """Choose one trip from a backlog for visual review without moving originals."""
    from cot_core.media_selections import media_files
    if not os.path.isdir(source_root):
        raise FileNotFoundError("Choose an existing parent folder containing trips.")
    folders = [name for name in sorted(os.listdir(source_root), key=str.casefold)
               if not name.startswith(".") and name.lower() not in
               {"exclude", "excluded", "output", "outputs", "temp", "tmp", "youtubevideos"}
               and os.path.isdir(os.path.join(source_root, name))
               and not os.path.islink(os.path.join(source_root, name))
               and media_files(os.path.join(source_root, name))]
    if not folders:
        raise ValueError("No trip subfolders with photos or videos were found.")
    win = ctk.CTkToplevel(parent)
    win.title("Backlog — Review Each Trip")
    fit_dialog_to_screen(win, width=740, height=390)
    win.transient(parent)
    ctk.CTkLabel(win, text="Select a trip, then visually review and exclude unwanted media.",
                 anchor="w", wraplength=680).pack(fill="x", padx=16, pady=12)
    ctk.CTkLabel(win, text="Original media stays in place; choices are saved per trip in .cot/show_exclude.json.",
                 anchor="w", wraplength=680).pack(fill="x", padx=16)
    select = ctk.StringVar(value=folders[0])
    ctk.CTkOptionMenu(win, variable=select, values=folders, width=610).pack(fill="x", padx=16, pady=16)
    def review():
        trip = os.path.join(source_root, select.get())
        open_media_picker(win, trip, on_saved=on_saved)
    ctk.CTkButton(win, text="Review Selected Trip", command=review).pack(padx=16, pady=10)
    ctk.CTkButton(win, text="Finished Reviewing Trips", command=win.destroy,
                  fg_color="#565656").pack(padx=16, pady=10)
    win.after(100, lambda: bring_dialog_to_front(win, parent))
    return win
