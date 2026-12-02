"""Review a locally rendered MP4 and its *draft* CSV metadata before upload.

Does not contact YouTube or modify source media. Metadata changes are written
atomically to the configured CSV, preserving all columns and other rows.
"""
import csv
import os
import subprocess
import sys
import tempfile
import threading
import queue
from cot_core.version_info import APP_VERSION
from tkinter import filedialog, messagebox

try:
    import customtkinter as ctk
except ImportError:
    ctk = None  # Pure draft/CSV helpers also run in headless automated tests.


def _norm(path):
    return os.path.normcase(os.path.realpath(path)) if path else ""


def _matching_row(rows, movie, source):
    from cot_core.draft_movie_link import MOVIE_COLUMNS

    movie_key = _norm(movie)
    source_key = _norm(source)
    by_movie = [index for index, row in enumerate(rows)
                if movie_key and any(_norm(row.get(key)) == movie_key for key in MOVIE_COLUMNS)]
    if len(by_movie) > 1:
        raise ValueError("Several drafts reference this MP4. Resolve duplicate links before editing.")
    if by_movie:
        known_source = _norm(rows[by_movie[0]].get("source_folder"))
        if source_key and known_source and known_source != source_key:
            raise ValueError("This MP4 is already saved against a different source folder.")
        return by_movie[0]
    if not source_key:
        return None
    exact = [i for i, row in enumerate(rows) if _norm(row.get("source_folder")) == source_key]
    if len(exact) > 1:
        if movie_key:
            # A second render can have its own draft. An explicit existing
            # draft target uses its persistent movie ID instead.
            return None
        raise ValueError("Several drafts use this source. Choose the finished MP4 for the draft to edit.")
    if exact:
        return exact[0]
    name = os.path.basename(os.path.normpath(source)).casefold()
    legacy = [i for i, row in enumerate(rows)
              if not row.get("source_folder")
              and str(row.get("folder_name") or "").casefold() == name
              and not any(row.get(key) for key in MOVIE_COLUMNS)]
    if len(legacy) > 1:
        raise ValueError("Multiple legacy drafts have this name. Review those rows before linking a movie.")
    return legacy[0] if legacy else None


def _read_csv(path, *, already_locked=False):
    from cot_core.upload_identity import ensure_movie_ids
    ensure_movie_ids(path, already_locked=already_locked)
    with open(path, newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames:
            raise ValueError("Metadata CSV has no headers")
        return list(reader.fieldnames), list(reader)


def _save_csv(path, fieldnames, rows):
    directory = os.path.dirname(os.path.abspath(path))
    fd, temp_name = tempfile.mkstemp(prefix="metadata_review_", suffix=".csv", dir=directory)
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def _play_movie(movie):
    if not movie or not os.path.isfile(movie):
        raise FileNotFoundError("Choose an existing MP4 first")
    if sys.platform == "win32":
        os.startfile(movie)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", movie])
    else:
        subprocess.Popen(["xdg-open", movie])



def create_manual_draft_row(movie_path=None, source=None):
    """Create a local metadata draft before or after rendering, never an upload."""
    if movie_path and not os.path.isfile(movie_path):
        raise ValueError("The selected finished MP4 does not exist.")
    if not movie_path and not (source and os.path.isdir(source)):
        raise ValueError("Choose a source trip folder or an existing MP4 for this draft.")
    source_dir = source if source and os.path.isdir(source) else os.path.dirname(movie_path)
    folder_name = (os.path.basename(os.path.normpath(source_dir)) if source and os.path.isdir(source)
                   else os.path.splitext(os.path.basename(movie_path))[0])
    # Keep the uploader's expected CSV schema and safe defaults.
    import youtube_meta as ym
    row = {key: "" for key in ym.CSV_FIELDS}
    row.update(video_file_silent=os.path.abspath(movie_path) if movie_path else "",
               folder_name=folder_name,
               source_folder=os.path.abspath(source) if source and os.path.isdir(source) else "",
               movie_id=__import__('uuid').uuid4().hex,
               location=ym.extract_location(folder_name),
               category=str(ym.YT_CATEGORY()),
               privacy="private",  # Manual drafts never default to public.
               made_for_kids=str(ym.YT_KIDS()),
               license=str(ym.YT_LICENSE()),
               comments=str(ym.YT_COMMENTS()),
               publish_time=str(ym.YT_PUBLISH()))
    return row


def open_draft_review(parent, *, movie=None, source=None, csv_path=None, on_saved=None,
                      target_folder=None, target_movie_id=None, fixed_movie=False):
    """Open a local review dialog; never uploads or changes live YouTube data."""
    if ctk is None:
        raise RuntimeError("customtkinter is required to display the draft review window")
    if not csv_path:
        try:
            import cot_config as cfg
            csv_path = cfg.get("CSV_PATH", "")
        except Exception:
            csv_path = ""

    if target_folder is not None and not str(target_folder).strip():
        raise ValueError("A saved trip name is required when linking an MP4 to an existing draft")
    win = ctk.CTkToplevel(parent)
    ai_request = None
    preview_request = None
    ai_responses = queue.Queue()
    # This editor belongs to its caller. Do not let its parent (Upload or
    # Metadata) obscure it while the user is reviewing unsaved text.
    win.transient(parent)
    def focus_editor():
        if not win.winfo_exists():
            return
        try:
            win.lift(parent)
            win.attributes("-topmost", True)
            win.focus_force()
            win.grab_set()  # prevents clicking the caller underneath the review dialog
            win.after(650, lambda: win.attributes("-topmost", False) if win.winfo_exists() else None)
        except Exception:
            pass
    def close_editor():
        if _draft_dirty() and not messagebox.askyesno(
            "Discard unsaved local metadata?",
            "Your edits have not been saved to the local metadata CSV. "
            "Close without saving them?", parent=win):
            return
        if ai_request is not None:
            ai_request.cancel()
        try:
            if win.grab_current() == win:
                win.grab_release()
        except Exception:
            pass
        win.destroy()
    win.protocol("WM_DELETE_WINDOW", close_editor)
    win.after(180, focus_editor)
    win.title(f"Local Metadata — Create / Edit — Toolkit v{APP_VERSION}")
    # Scale the local draft editor to the available display, without placing
    # Save/Close below the taskbar on 768px or high-DPI laptop screens.
    from cot_core.window_geometry import fit_dialog_to_screen
    fit_dialog_to_screen(win, width=920, height=740, min_width=580, min_height=490)
    win.grid_columnconfigure(0, weight=1)
    win.grid_rowconfigure(6, weight=1, minsize=120)

    movie_var = ctk.StringVar(value=movie if movie and os.path.isfile(movie) else "")
    source_var = ctk.StringVar(value=source or "")
    source_frame = ctk.CTkFrame(win, fg_color="transparent")
    source_frame.grid(row=0, column=0, sticky="ew", padx=14, pady=(8, 0))
    source_frame.grid_columnconfigure(1, weight=1)
    ctk.CTkLabel(source_frame, text="Source Folder:").grid(row=0, column=0, sticky="w", padx=4)
    ctk.CTkLabel(source_frame, textvariable=source_var, anchor="w", wraplength=490).grid(row=0, column=1, sticky="ew", padx=4)
    def choose_source_folder():
        nonlocal source
        start = source if source and os.path.isdir(source) else os.path.expanduser("~")
        folder = filedialog.askdirectory(parent=win, initialdir=start,
               mustexist=True, title="Choose SOURCE FOLDER (photos and video clips; not an MP4)")
        if not folder or _norm(folder) == _norm(source):
            return
        known_source = selected_source()
        if (target_movie_id or target_folder) and known_source and _norm(folder) != _norm(known_source):
            messagebox.showerror("Different saved draft",
                "This saved draft belongs to " + known_source + ". Close this editor to choose another trip.", parent=win)
            return
        changing_trip = bool(source)
        if changing_trip and (movie_var.get().strip() or _draft_dirty()) and not messagebox.askyesno(
                "Switch source folder?",
                "This clears the selected MP4 and discards unsaved edits for the previous trip. Continue?", parent=win):
            return
        source = folder
        source_var.set(folder)
        if changing_trip:
            movie_var.set("")
        reload_metadata(force=True)
        load_seed_notes()
    ctk.CTkButton(source_frame, text="Browse Source Folder", width=155,
                  command=choose_source_folder, state="disabled" if fixed_movie else "normal").grid(row=0, column=2, padx=4)
    ctk.CTkLabel(win, text="Finished Movie: choose an EXISTING MP4 file; required for upload, optional while drafting.", anchor="w").grid(row=1, column=0, sticky="ew", padx=16, pady=(6, 2))
    header = ctk.CTkFrame(win)
    header.grid(row=2, column=0, sticky="ew", padx=14)
    header.grid_columnconfigure(0, weight=1)
    ctk.CTkEntry(header, textvariable=movie_var, state="readonly" if fixed_movie else "normal").grid(row=0, column=0, sticky="ew", padx=4, pady=6)

    def choose_movie():
        start = next((v for v in (os.path.dirname(movie_var.get().strip()), source, os.path.expanduser("~"))
                      if v and os.path.isdir(v)), os.path.expanduser("~"))
        path = filedialog.askopenfilename(parent=win, initialdir=start,
                   title="Choose an existing FINISHED MP4 file (not a folder)",
                   filetypes=[("MP4 movies", "*.mp4")])
        if path:
            if _draft_dirty() and not messagebox.askyesno(
                "Discard unsaved local metadata?",
                "Changing movies will replace the unsaved title, description and tags. Continue?", parent=win):
                return
            movie_var.set(path)
            reload_metadata(force=True)

    ctk.CTkButton(header, text="Browse Finished MP4", width=175, command=choose_movie, state="disabled" if fixed_movie else "normal").grid(row=0, column=1, padx=4)
    def play():
        try:
            _play_movie(movie_var.get().strip())
        except Exception as exc:
            messagebox.showerror("Cannot play movie", str(exc), parent=win)
    ctk.CTkButton(header, text="Play Movie", width=105, command=play).grid(row=0, column=2, padx=4)

    status = ctk.StringVar(value="")
    ctk.CTkLabel(win, textvariable=status, text_color="gray", anchor="w", wraplength=830).grid(row=3, column=0, sticky="ew", padx=16, pady=6)
    ctk.CTkLabel(win, text="Title:", anchor="w").grid(row=4, column=0, sticky="ew", padx=16)
    title = ctk.CTkEntry(win)
    title.grid(row=5, column=0, sticky="ew", padx=14, pady=4)

    # The metadata + AI controls scroll together. Save/Close below are pinned,
    # even when the AI prompt preview is expanded on a short Windows display.
    editor_scroll = ctk.CTkScrollableFrame(win, height=280)
    editor_scroll.grid(row=6, column=0, sticky="nsew", padx=14, pady=4)
    editor_scroll.grid_columnconfigure(0, weight=1)
    body = ctk.CTkFrame(editor_scroll)
    body.grid(row=0, column=0, sticky="ew", padx=2, pady=3)
    body.grid_columnconfigure(0, weight=1)
    body.grid_rowconfigure(1, weight=1)
    ctk.CTkLabel(body, text="Description:", anchor="w").grid(row=0, column=0, sticky="ew", padx=6)
    description = ctk.CTkTextbox(body, height=105, wrap="word")
    description.grid(row=1, column=0, sticky="nsew", padx=6, pady=4)
    ctk.CTkLabel(body, text="Tags (comma separated):", anchor="w").grid(row=2, column=0, sticky="ew", padx=6)
    tags = ctk.CTkTextbox(body, height=45, wrap="word")
    tags.grid(row=3, column=0, sticky="ew", padx=6, pady=(3, 8))

    current = {"row": None, "fields": None, "rows": None,
               "snapshot": None, "baseline": None}

    def _draft_fields():
        return (title.get(), description.get("1.0", "end-1c"),
                tags.get("1.0", "end-1c"))

    def _draft_dirty():
        baseline = current["baseline"]
        return baseline is not None and _draft_fields() != baseline

    def selected_source():
        index = current["row"]
        return str(current["rows"][index].get("source_folder") or "") if index is not None else ""

    def _find_row(rows):
        if target_movie_id:
            matches = [i for i, r in enumerate(rows) if
                       str(r.get("movie_id") or "").strip() == str(target_movie_id).strip()]
        elif target_folder:
            index = _matching_row(rows, movie_var.get().strip(), source)
            if index is not None:
                return index
            matches = [i for i, row in enumerate(rows)
                       if not row.get("source_folder")
                       and str(row.get("folder_name") or "").casefold() == target_folder.casefold()]
        else:
            return _matching_row(rows, movie_var.get().strip(), source)
        if len(matches) != 1:
            raise ValueError("Saved draft identity is missing or duplicated. Refresh and choose again.")
        index = matches[0]
        known_source = rows[index].get("source_folder")
        if source and known_source and _norm(known_source) != _norm(source):
            raise ValueError("The saved draft belongs to a different source folder.")
        return index

    def _target_csv():
        if not csv_path:
            raise ValueError("No metadata CSV path is configured. Set CSV_PATH in Settings before saving.")
        return os.path.abspath(csv_path)

    def reload_metadata(force=False):
        if not force and _draft_dirty() and not messagebox.askyesno(
            "Discard unsaved local metadata?",
            "Reloading removes unsaved title, description and tag edits. Continue?", parent=win):
            return
        invalidate_ai()
        current.update(row=None, fields=None, rows=None, snapshot=None, baseline=None)
        title.delete(0, "end")
        description.delete("1.0", "end")
        tags.delete("1.0", "end")
        try:
            file_path = _target_csv()
            if os.path.isfile(file_path):
                fields, rows = _read_csv(file_path)
                row_index = _find_row(rows)
                current.update(row=row_index, fields=fields, rows=rows,
                               snapshot=(fields[:], [r.copy() for r in rows]))
                if row_index is not None:
                    data = rows[row_index]
                    if not movie_var.get().strip():
                        existing_movie = next((data.get(key, "") for key in
                                               ("video_file_music", "video_file_silent", "video_file")
                                               if data.get(key) and os.path.isfile(data[key])), "")
                        if existing_movie:
                            movie_var.set(existing_movie)
                    title.insert(0, data.get("title", ""))
                    description.insert("1.0", data.get("description", ""))
                    tags.insert("1.0", data.get("tags", ""))
                    status.set("Draft loaded. Edit, then Save Local Metadata. Upload is a separate step.")
                else:
                    status.set("No saved draft for this source or movie. Enter title, description and tags, then Save Local Metadata.")
            else:
                current.update(row=None, fields=None, rows=None, snapshot=None)
                status.set("No draft yet. Enter your own title, description and tags, then Save Local Metadata.")
        except Exception as exc:
            status.set(f"Could not load metadata: {exc}")
        finally:
            current["baseline"] = _draft_fields()

    def save():
        from cot_core.metadata_validation import validate_metadata_fields
        try:
            new_title, new_desc, new_tags = validate_metadata_fields(
                title.get(), description.get("1.0", "end-1c"), tags.get("1.0", "end-1c"))
        except (TypeError, ValueError) as exc:
            messagebox.showerror("Invalid metadata", str(exc), parent=win)
            return
        try:
            file_path = _target_csv()
            movie_path = movie_var.get().strip()
            if movie_path and not os.path.isfile(movie_path):
                raise ValueError("The selected MP4 was not found.")
            if not movie_path and not (source and os.path.isdir(source)):
                raise ValueError("Choose a trip folder for pre-render drafts, or an existing MP4.")
            if os.path.isfile(file_path):
                fields, rows = _read_csv(file_path)
                snapshot = current["snapshot"]
                if snapshot is None or fields != snapshot[0] or rows != snapshot[1]:
                    raise RuntimeError("Metadata was changed elsewhere. Reload before saving.")
            else:
                if current["snapshot"] is not None:
                    raise RuntimeError("Metadata CSV was removed since loading. Reload before saving.")
                import youtube_meta as ym
                fields, rows = list(ym.CSV_FIELDS), []
            index = _find_row(rows)
            if current["row"] is not None and index != current["row"]:
                raise RuntimeError("Movie metadata mapping changed. Reload before saving.")
            if index is None:
                if source:
                    folder = os.path.basename(os.path.normpath(source)).casefold()
                    conflicting = [r for r in rows if r.get("folder_name", "").casefold() == folder
                        and (r.get("source_folder") and _norm(r.get("source_folder")) == _norm(source)
                             or not r.get("source_folder") and not any(r.get(k) for k in
                                ("video_file_silent", "video_file_music", "video_file")))]
                    if conflicting:
                        raise RuntimeError("An unlinked draft already uses this exact source. Open that draft instead.")
                row = create_manual_draft_row(movie_path or None, source)
                if movie_path:
                    from cot_core.draft_movie_link import link_movie_to_metadata_row
                    # Validate path uniqueness against existing records first.
                    rows.append(row)
                    link_movie_to_metadata_row(rows, len(rows)-1, movie_path)
                else:
                    rows.append(row)
            else:
                row = rows[index]
                # A saved draft may point to a stale MP4. Changing the link is
                # deliberate, never automatic; no original media is modified.
                from cot_core.draft_movie_link import link_movie_to_metadata_row, MovieLinkConflict
                try:
                    link_movie_to_metadata_row(rows, index, movie_path)
                except MovieLinkConflict as conflict:
                    if not messagebox.askyesno("Replace finished MP4 link?",
                        "This draft already references:\n\n" +
                        "\n".join(conflict.existing) + "\n\nUse the newly selected MP4 instead?\n" +
                        conflict.requested + "\n\nOnly the saved link changes; original files are untouched.",
                        parent=win):
                        status.set("MP4 link unchanged; nothing saved.")
                        return
                    link_movie_to_metadata_row(rows, index, movie_path, allow_replace=True)
            if source and not row.get("source_folder"):
                if index is not None and not messagebox.askyesno("Confirm legacy draft source",
                        f"Link the saved draft to this exact source folder?\n\n{source}", parent=win):
                    return
                row["source_folder"] = os.path.abspath(source)
            row.update(title=new_title, description=new_desc, tags=new_tags)
            if "review_state" in fields and movie_path:
                row["review_state"] = "reviewed"
            from cot_core.file_lock import file_lock
            from cot_core.upload_identity import normal_path
            with file_lock(normal_path(file_path) + ".lock"):
                latest = _read_csv(file_path, already_locked=True) if os.path.isfile(file_path) else None
                if latest != current["snapshot"]:
                    raise RuntimeError("Metadata changed while you were reviewing. Reload before saving.")
                _save_csv(file_path, fields, rows)
            reload_metadata(force=True)
            status.set(("Saved locally — MP4 linked. Close this editor, then use Refresh Movies and upload your selected movie."
                        if movie_path else "Metadata saved locally. Choose a finished MP4 and Save again before upload."))
            messagebox.showinfo("Metadata saved",
                f"Saved metadata for {os.path.basename(movie_path)}."
                if movie_path else "Saved the local metadata draft.", parent=win)
            if on_saved is not None:
                on_saved(movie_path, source)
            if fixed_movie:
                close_editor()
        except Exception as exc:
            messagebox.showerror("Save failed", str(exc), parent=win)

    notes_frame = ctk.CTkFrame(editor_scroll)
    notes_frame.grid(row=1, column=0, sticky="ew", padx=2, pady=(5, 4))
    notes_frame.grid_columnconfigure(0, weight=1)
    ctk.CTkLabel(notes_frame,
        text="OPTIONAL LOCAL AI DRAFT — factual notes and instructions (never invent experiences)",
        font=ctk.CTkFont(weight="bold"), anchor="w").grid(
            row=0, column=0, sticky="ew", padx=6)
    seed_notes = ctk.CTkTextbox(notes_frame, height=46, wrap="word")
    seed_notes.grid(row=1, column=0, sticky="ew", padx=6, pady=(0, 5))
    def load_seed_notes():
        if not source:
            return
        try:
            import youtube_meta as ym
            seed_notes.insert("1.0", ym.load_seeds(os.path.basename(os.path.normpath(source))))
        except Exception:
            pass
    load_seed_notes()
    ctk.CTkLabel(notes_frame, text="Video-specific writing instructions (global style is in Launcher → Settings):",
                 anchor="w").grid(row=2, column=0, sticky="ew", padx=6, pady=(2, 0))
    ai_instructions = ctk.CTkTextbox(notes_frame, height=40, wrap="word")
    ai_instructions.grid(row=3, column=0, sticky="ew", padx=6, pady=2)
    model_status = ctk.StringVar(value="Checking Local LLM status…")
    ctk.CTkLabel(notes_frame, textvariable=model_status, anchor="w", wraplength=810,
                 text_color="gray").grid(row=4, column=0, sticky="ew", padx=6, pady=(2, 3))

    model_checks = queue.Queue()
    model_checking = False

    def poll_model_checks():
        nonlocal model_checking
        try:
            result = model_checks.get_nowait()
        except queue.Empty:
            if win.winfo_exists() and model_checking:
                win.after(125, poll_model_checks)
            return
        model_checking = False
        check_model_btn.configure(state="normal")
        model_status.set(result)

    def check_local_model():
        nonlocal model_checking
        if model_checking:
            return
        try:
            from cot_core.metadata_llm_settings import get_metadata_llm_settings, require_metadata_llm
            settings = get_metadata_llm_settings()
            require_metadata_llm(settings)
        except Exception as exc:
            model_status.set("Local AI not configured: " + str(exc))
            return
        model_checking = True
        check_model_btn.configure(state="disabled")
        model_status.set("Checking " + settings.model + " on your local server…")
        def verify():
            try:
                from cot_core.local_llm import get_models
                models = get_models(settings.endpoint, timeout=4)
                result = ("Local LLM responding — model: " + settings.model
                          if settings.model in models else
                          "Server responding, but selected model not listed: " + settings.model)
            except Exception as exc:
                result = "Local LLM connection failed: " + str(exc)
            model_checks.put(result)
        threading.Thread(target=verify, daemon=True).start()
        win.after(125, poll_model_checks)

    def target_paths():
        return (_norm(source), _norm(movie_var.get().strip()))

    def ai_inputs():
        index, rows = current["row"], current["rows"]
        draft_id = rows[index].get("movie_id") if index is not None and rows is not None else None
        return (target_paths(), draft_id, _draft_fields(),
                seed_notes.get("1.0", "end-1c"), ai_instructions.get("1.0", "end-1c"))

    def prepare_prompt(inputs):
        from cot_core import local_draft_ai
        movie_for_ai = movie_var.get().strip()
        if not ((source and os.path.isdir(source)) or (movie_for_ai and os.path.isfile(movie_for_ai))):
            raise ValueError("Select a source folder or an existing finished MP4 first.")
        folder = (os.path.basename(os.path.normpath(source)) if source and os.path.isdir(source)
                  else os.path.splitext(os.path.basename(movie_for_ai))[0])
        _, _, fields, notes, instructions = inputs
        settings = local_draft_ai.get_metadata_llm_settings()
        prompt = local_draft_ai.build_local_metadata_prompt(
            folder, *fields, notes, instructions, settings=settings)
        return settings, prompt

    def preview_local_prompt():
        nonlocal preview_request
        try:
            inputs = ai_inputs()
            settings, prompt = prepare_prompt(inputs)
            preview_request = (inputs, settings, prompt)
            prompt_preview.delete("1.0", "end")
            prompt_preview.insert("1.0", prompt)
            prompt_preview.grid()
            status.set("Prompt preview displayed below. It was NOT sent to the local LLM.")
        except Exception as exc:
            status.set("Cannot preview local prompt: " + str(exc))

    ai_tools = ctk.CTkFrame(notes_frame, fg_color="transparent")
    ai_tools.grid(row=5, column=0, sticky="ew", pady=(2, 3))
    check_model_btn = ctk.CTkButton(ai_tools, text="Check Local LLM", width=145,
                                   command=check_local_model)
    check_model_btn.pack(side="left", padx=5)
    ctk.CTkButton(ai_tools, text="Preview AI Prompt", width=145,
                  command=preview_local_prompt).pack(side="left", padx=5)
    prompt_preview = ctk.CTkTextbox(notes_frame, height=78, wrap="word")
    prompt_preview.grid(row=6, column=0, sticky="ew", padx=6, pady=(3, 4))
    prompt_preview.grid_remove()
    win.after(180, check_local_model)

    # The main actions form a *fixed two-row footer*: no horizontal packed row
    # can push Save or Close outside the window at Windows scaling.
    actions = ctk.CTkFrame(win)
    actions.grid(row=7, column=0, sticky="ew", padx=14, pady=(4, 8))
    for column in range(3):
        actions.grid_columnconfigure(column, weight=1)

    def generate_ai():
        nonlocal ai_request
        if ai_request is not None:
            return
        from cot_core.live_rewrite import request_metadata_draft
        from cot_core.local_llm import ChatCancellation, LocalLLMCancelled
        from cot_core.metadata_llm_settings import require_metadata_llm
        inputs = ai_inputs()
        if any(inputs[2][:2]) and not messagebox.askyesno(
            "Regenerate draft", "Use the current title and description as guidance? "
            "Your saved metadata remains unchanged until you save the new draft.", parent=win):
            return
        try:
            if preview_request is not None and preview_request[0] == inputs:
                _, settings, prompt = preview_request
            else:
                settings, prompt = prepare_prompt(inputs)
            require_metadata_llm(settings)
        except (ValueError, RuntimeError) as exc:
            status.set(f"Cannot start AI generation: {exc}")
            return
        cancellation = ChatCancellation()
        ai_request = cancellation
        ai_btn.configure(state="disabled")
        stop_ai_btn.configure(state="normal", fg_color="#B91C1C")
        status.set("Generating an optional AI draft; nothing is uploaded or saved until you approve it...")

        def worker():
            try:
                result = request_metadata_draft(settings, prompt, cancellation=cancellation)
                ai_responses.put((inputs, result, None))
            except LocalLLMCancelled:
                ai_responses.put((inputs, None, None))
            except Exception as exc:
                ai_responses.put((inputs, None, str(exc)))
        threading.Thread(target=worker, daemon=True).start()
        poll_ai_results()

    def poll_ai_results():
        nonlocal ai_request
        try:
            inputs, result, error = ai_responses.get_nowait()
        except queue.Empty:
            if win.winfo_exists() and ai_request is not None:
                win.after(120, poll_ai_results)
            return
        cancelled = ai_request.cancelled
        ai_request = None
        ai_btn.configure(state="normal")
        stop_ai_btn.configure(state="disabled", fg_color=("#B0B0B0", "#555555"))
        latest = ai_inputs()
        if cancelled or latest[:2] != inputs[:2]:
            return
        if error is not None:
            status.set("AI generation failed. Your draft is unchanged. " + error)
            return
        if (latest != inputs and not messagebox.askyesno("Apply a draft based on earlier edits?",
                "The metadata or prompt inputs changed during generation. "
                "Apply the suggestion to the current unsaved fields?", parent=win)):
            status.set("AI suggestion discarded. Your newer manual edits are unchanged.")
            return
        if ai_inputs()[:2] != inputs[:2]:
            return
        title.delete(0, "end")
        title.insert(0, result[0])
        description.delete("1.0", "end")
        description.insert("1.0", result[1])
        tags.delete("1.0", "end")
        tags.insert("1.0", result[2])
        status.set("AI suggestion ready. Review and edit the text, then choose Save Local Metadata to accept.")

    ai_btn = ctk.CTkButton(actions, text="Generate AI Draft (Optional)", command=generate_ai)
    ai_btn.grid(row=0, column=0, sticky="ew", padx=5, pady=3)

    def stop_ai():
        if ai_request is not None:
            invalidate_ai()
            status.set("Stopped waiting for the local model. Your draft is unchanged.")

    stop_ai_btn = ctk.CTkButton(
        actions, text="Stop AI", command=stop_ai,
        state="disabled", fg_color=("#B0B0B0", "#555555"), width=80)
    stop_ai_btn.grid(row=0, column=1, sticky="ew", padx=5, pady=3)
    ctk.CTkButton(actions, text="Discard / Reload", command=reload_metadata).grid(
        row=0, column=2, sticky="ew", padx=5, pady=3)
    ctk.CTkButton(actions, text="Save Local Metadata", command=save).grid(
        row=1, column=0, columnspan=2, sticky="ew", padx=5, pady=3)
    ctk.CTkButton(actions, text="Decline / Cancel" if fixed_movie else "Close", fg_color="gray", command=close_editor).grid(
        row=1, column=2, sticky="ew", padx=5, pady=3)

    def invalidate_ai():
        nonlocal preview_request
        preview_request = None
        prompt_preview.grid_remove()
        if ai_request is not None:
            ai_request.cancel()
            stop_ai_btn.configure(state="disabled", fg_color=("#B0B0B0", "#555555"))

    displayed_target = target_paths()

    def target_changed(*_):
        nonlocal displayed_target
        new_target = target_paths()
        if new_target != displayed_target:
            displayed_target = new_target
            invalidate_ai()
            seed_notes.delete("1.0", "end")
            ai_instructions.delete("1.0", "end")

    movie_var.trace_add("write", target_changed)
    source_var.trace_add("write", target_changed)
    win.bind("<Destroy>", lambda event: ai_request.cancel()
             if event.widget is win and ai_request is not None else None, add="+")
    reload_metadata()
    win.lift()
    return win
