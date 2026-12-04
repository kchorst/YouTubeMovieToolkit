"""
cot_gui/cot_base_gui.py  v2.4
Shared base for Video Toolkit tool windows.

SCRIPTS_DIR is read from the COT_SCRIPTS_DIR environment variable,
which master_launcher.py sets to the toolkit folder before spawning
any child process. This avoids __file__ resolving incorrectly on Windows.
"""

import os
from functools import partial
import sys
import subprocess
import socket
from pathlib import Path
from tkinter import messagebox

# ── Resolve toolkit folder reliably ──────────────────────────
# master_launcher sets COT_SCRIPTS_DIR = path to toolkit folder
SCRIPTS_DIR = os.environ.get(
    "COT_SCRIPTS_DIR",
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
sys.path.insert(0, SCRIPTS_DIR)

import customtkinter as ctk
import json
from cot_core.gui_child import launch_gui_child, record_handoff, watch_gui_child
from cot_core.window_geometry import fit_dialog_to_screen
from cot_gui.keyboard_navigation import install_keyboard_navigation
from cot_gui.ui_dispatch import UiDispatch

_POPEN_FLAGS = {}
if sys.platform == "win32":
    _POPEN_FLAGS["creationflags"] = subprocess.CREATE_NO_WINDOW

def handoff_to_next(parent, script_name, *, on_ready=None, project_path=None, movie_path=None,
                    output_dir=None, upload_selection=None, extra_env=None):
    """Open a validated tool and keep the current screen until it reports readiness."""
    if getattr(parent, "_handoff_in_progress", False):
        return False
    if hasattr(parent, "_can_navigate") and not parent._can_navigate():
        return False

    env = os.environ.copy()
    for key in ("COT_PROJECT_PATH", "COT_MOVIE_PATH", "COT_OUTPUT_DIR", "COT_UPLOAD_SELECTION"):
        env.pop(key, None)
    if upload_selection is not None:
        if script_name != "upload_gui.py" or not isinstance(upload_selection, (list, tuple)) or not upload_selection:
            raise ValueError("Upload handoff requires an explicit nonempty movie list")
        movies = []
        for movie in upload_selection:
            if not isinstance(movie, str) or not movie.lower().endswith(".mp4") or not os.path.isfile(movie):
                raise ValueError("Batch upload selection contains an invalid MP4")
            movies.append(os.path.abspath(movie))
        env["COT_UPLOAD_SELECTION"] = json.dumps(movies)
    for key, value, check in (
            ("COT_PROJECT_PATH", project_path, os.path.isdir),
            ("COT_MOVIE_PATH", movie_path, os.path.isfile),
            ("COT_OUTPUT_DIR", output_dir, os.path.isdir)):
        if value:
            if not check(value):
                raise FileNotFoundError(value)
            env[key] = os.path.abspath(value)
    if extra_env:
        env.update(extra_env)

    child = launch_gui_child(SCRIPTS_DIR, script_name, env)
    parent._handoff_in_progress = True

    def ready():
        record_handoff(child.process.pid)
        if on_ready is not None:
            on_ready()
        parent._handoff_in_progress = False
        if parent.winfo_exists():
            parent.destroy()

    def exit_before_ready(status, reason):
        parent._handoff_in_progress = False
        detail = child.diagnostic_tail() or reason or f"The child closed before navigation (exit {status})."
        messagebox.showerror("Next step could not open",
                             f"The current screen has been kept open.\n\n{detail}",
                             parent=parent)

    watch_gui_child(parent.after, child, on_ready=ready, on_exit=exit_before_ready,
                    watch_exit=False)
    return True


from cot_core.version_info import APP_VERSION, INSTALL_DIR
from cot_core.settings_store import bootstrap, settings_file
bootstrap(SCRIPTS_DIR)
MASTER_CONFIG_PATH = settings_file("master_config.json")


def _get_theme():
    try:
        with open(MASTER_CONFIG_PATH) as f:
            cfg = json.load(f)
        return cfg.get("theme", "system"), cfg.get("accent", "blue")
    except Exception:
        return "system", "blue"


_theme, _accent = _get_theme()
ctk.set_appearance_mode(_theme)
ctk.set_default_color_theme(_accent)

LOG_COLORS = {
    "success": "#4CAF50",
    "error":   "#F44336",
    "info":    "#9E9E9E",
    "header":  "#4FC3F7",
    "normal":  "",
 }

def _focus_window(win):
    """
    Reliably bring a window to the front on Windows.
    - topmost True forces it above everything including taskbar
    - lift + focus_force claim keyboard focus
    - Two-stage release: stay topmost for 600ms so Windows finishes
      compositing, then release so it behaves normally afterwards
    """
    def _do():
        try:
            win.attributes("-topmost", True)
            win.lift()
            win.focus_force()
            win.after(600, _release)
        except Exception:
            pass

    def _release():
        try:
            win.attributes("-topmost", False)
            win.lift()
        except Exception:
            pass

    win.after(80, _do)

def bring_dialog_to_front(dialog, parent=None):
    """Raise a modal dialog above its parent and give it keyboard focus (Windows may open it behind)."""
    try:
        dialog.lift(parent) if parent is not None else dialog.lift()
        dialog.attributes("-topmost", True)
        dialog.focus_force()
        dialog.after(700, lambda: dialog.attributes("-topmost", False) if dialog.winfo_exists() else None)
    except Exception:
        pass


class CotBaseWindow(ctk.CTk):
    """
    Row layout:
      0 — nav bar  (Back to Launcher | title)
      1 — options_frame  (subclass fills)
      2 — buttons_frame  (subclass fills)
      3 — log textbox    (expands)
      4 — progress bar
      5 — status bar
    """

    def __init__(self, title: str, subtitle: str = "",
                 width: int = 700, height: int = 580,
                 scroll_options: bool = False):
        self._scroll_options = scroll_options
        super().__init__()
        self._ui_dispatch = UiDispatch(self)
        install_keyboard_navigation(self)
        self.title(f"{title} — Toolkit v{APP_VERSION}")
        self._window_client_width, self._window_client_height = fit_dialog_to_screen(
            self, width=width, height=height, min_width=560, min_height=460)
        self._build_shell(title, subtitle)
        _focus_window(self)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        ready = os.environ.get("COT_CHILD_READY_FILE", "").strip()
        if ready:
            attempts = [0]

            def signal_ready():
                # The window may not be mapped yet while the subclass is still
                # loading data, so keep retrying until it is viewable.
                try:
                    if self.winfo_viewable():
                        self.update_idletasks()
                        Path(ready).write_text(str(os.getpid()), encoding="ascii")
                        return
                    attempts[0] += 1
                    if attempts[0] < 600:
                        self.after(100, signal_ready)
                except Exception:
                    pass
            self.after(250, signal_ready)

    def _build_shell(self, title: str, subtitle: str):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        # ── Row 0: Nav bar ────────────────────────────────────────
        nav = ctk.CTkFrame(self, corner_radius=0, height=46)
        nav.grid(row=0, column=0, sticky="ew")
        nav.grid_propagate(False)
        nav.grid_columnconfigure(1, weight=1)

        self.back_btn = ctk.CTkButton(
            nav, text="< Back to Launcher", width=140, height=30,
            fg_color="transparent", border_width=1,
            command=self._back_to_launcher,
        )
        self.back_btn.grid(row=0, column=0, padx=(10, 6), pady=8, sticky="w")

        ctk.CTkLabel(
            nav,
            text=title + (f"  |  {subtitle}" if subtitle else ""),
            font=ctk.CTkFont(size=13, weight="bold"), anchor="w"
        ).grid(row=0, column=1, sticky="w", padx=4, pady=8)

        # ── Row 1: Options ────────────────────────────────────────
        # Long creation forms must scroll instead of pushing Create/Stop/Next
        # below the screen edge on typical Windows display scaling.
        if self._scroll_options:
            # Reserve room for the action rows and status even at 125–200% DPI.
            # The form scrolls independently; Create/Play/Stop must never leave view.
            form_height = max(115, min(265, self._window_client_height - 290))
            self.options_frame = ctk.CTkScrollableFrame(self, height=form_height)
        else:
            self.options_frame = ctk.CTkFrame(self)
        self.options_frame.grid(row=1, column=0, sticky="ew",
                                padx=14, pady=(10, 0))
        self.options_frame.grid_columnconfigure(0, weight=1)

        # ── Row 2: Buttons ────────────────────────────────────────
        self.buttons_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.buttons_frame.grid(row=2, column=0, sticky="ew",
                                padx=14, pady=(8, 0))
        self.buttons_frame.grid_columnconfigure((0, 1, 2), weight=1)

        # ── Row 3: Log ────────────────────────────────────────────
        log_wrap = ctk.CTkFrame(self)
        log_wrap.grid(row=3, column=0, sticky="nsew", padx=14, pady=(8, 0))
        log_wrap.grid_columnconfigure(0, weight=1)
        log_wrap.grid_rowconfigure(0, weight=1)

        self._log_box = ctk.CTkTextbox(
            log_wrap,
            font=ctk.CTkFont(family="Courier New", size=11),
            wrap="word", state="disabled",
        )
        self._log_box.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)

        # ── Row 4: Progress bar ───────────────────────────────────
        self._progress = ctk.CTkProgressBar(self, mode="indeterminate")
        self._progress.grid(row=4, column=0, sticky="ew", padx=14, pady=(4, 0))
        self._progress.grid_remove()

        # ── Row 5: Status bar ─────────────────────────────────────
        sbar = ctk.CTkFrame(self, height=36, corner_radius=0)
        sbar.grid(row=5, column=0, sticky="ew", pady=(4, 0))
        sbar.grid_propagate(False)
        sbar.grid_columnconfigure(0, weight=1)
        self._status_label = ctk.CTkLabel(
            sbar, text=f"Ready  |  Toolkit v{APP_VERSION}  |  {INSTALL_DIR}",
            font=ctk.CTkFont(size=11, weight="bold"), text_color="gray",
            anchor="w", justify="left", wraplength=max(120, self._window_client_width - 28)
        )
        self._status_label.grid(row=0, column=0, sticky="w", padx=10)

    # ── Public API ────────────────────────────────────────────────

    def post_ui(self, callback, *args):
        self._ui_dispatch.post(callback, *args)

    def log(self, msg: str, kind: str = "normal"):
        self.post_ui(self._append_log, msg, kind)

    def set_status(self, msg: str):
        self.post_ui(partial(self._status_label.configure, text=msg, text_color="gray"))

    def set_feedback(self, kind: str, msg: str):
        """Persistent, visible, non-modal action acknowledgement across tool windows."""
        markers = {"success": "✓", "error": "!", "warning": "!", "running": "…", "info": "·"}
        colors = {"success": "#2FA572", "error": "#E85D5D", "warning": "#D7A542",
                  "running": "#4EA5DC", "info": "gray"}
        self.post_ui(partial(self._status_label.configure,
                             text=f"{markers.get(kind, '·')} {msg}",
                             text_color=colors.get(kind, "gray")))

    def show_progress(self):
        self.post_ui(self._progress.grid)
        self.post_ui(self._progress.start)

    def hide_progress(self):
        self.post_ui(self._progress.stop)
        self.post_ui(self._progress.grid_remove)

    def clear_log(self):
        self.post_ui(self._clear_log)

    # ── Internal ──────────────────────────────────────────────────

    def _append_log(self, msg: str, kind: str):
        self._log_box.configure(state="normal")
        color = LOG_COLORS.get(kind, "")
        if color:
            tag = f"tag_{kind}"
            self._log_box.tag_config(tag, foreground=color)
            self._log_box.insert("end", msg + "\n", tag)
        else:
            self._log_box.insert("end", msg + "\n")
        last_line = int(self._log_box.index("end-1c").partition(".")[0])
        if last_line > 2200:
            self._log_box.delete("1.0", f"{last_line - 2000}.0")
        self._log_box.configure(state="disabled")
        self._log_box.see("end")

    def _clear_log(self):
        self._log_box.configure(state="normal")
        self._log_box.delete("1.0", "end")
        self._log_box.configure(state="disabled")

    def _can_navigate(self):
        if getattr(self, "_handoff_in_progress", False):
            return False
        if getattr(self, "_running", False) or getattr(self, "_busy", False):
            messagebox.showwarning("Operation still running",
                "Finish the operation or press Stop and wait for confirmation before leaving.", parent=self)
            return False
        return True

    def _on_close(self):
        if self._can_navigate():
            self.destroy()

    def _back_to_launcher(self):
        if not self._can_navigate():
            return
        from cot_core.version_info import installation_instance_port
        found = False
        try:
            with socket.create_connection(("127.0.0.1", installation_instance_port()), timeout=0.5) as connection:
                connection.sendall(b"SHOW\n")
            found = True
        except OSError:
            pass
        if not found:
            launcher = os.path.join(SCRIPTS_DIR, "master_launcher.py")
            env = os.environ.copy()
            env["COT_SCRIPTS_DIR"] = SCRIPTS_DIR
            try:
                subprocess.Popen([sys.executable, launcher], cwd=SCRIPTS_DIR, env=env, **_POPEN_FLAGS)
            except Exception as exc:
                messagebox.showerror("Launcher failed", str(exc), parent=self)
                return
        self.destroy()
