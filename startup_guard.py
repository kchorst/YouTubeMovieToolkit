"""Start the GUI and show a useful error instead of silently exiting under pythonw.

The startup log is stored in the user's toolkit settings directory. No project
media, preferences, or YouTube authentication files are altered by this guard.
"""
from pathlib import Path
import os
import runpy
import sys
import traceback

HERE = Path(__file__).resolve().parent
LOG_DIR = Path(os.getenv('APPDATA') or (Path.home() / '.config')) / 'YouTubeVideoToolkit'
LOG_PATH = LOG_DIR / 'startup_error.log'


def report_failure(error: BaseException) -> None:
    detail = ''.join(traceback.format_exception(type(error), error, error.__traceback__))
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open('a', encoding='utf-8') as stream:
            stream.write('\n=== GUI startup failure ===\n' + detail + '\n')
    except OSError:
        pass
    msg = ('YouTube Video Toolkit could not start.\n\n'
           f'{type(error).__name__}: {error}\n\n'
           f'Details: {LOG_PATH}\n\n'
           'If a package is missing, install requirements.txt using the same Python.')
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror('Toolkit startup failed', msg, parent=root)
        root.destroy()
    except Exception:
        print(msg, file=sys.stderr)
        print(detail, file=sys.stderr)


def check_ui() -> int:
    """Exercise the real launcher in an isolated release-gate process."""
    import customtkinter as ctk

    from cot_core.version_info import APP_VERSION
    from master_launcher import MasterLauncher

    ctk.set_appearance_mode("system")
    app = MasterLauncher()
    try:
        app.update_idletasks()
        app.update()
        if not app.winfo_viewable() or f"v{APP_VERSION}" not in app.title():
            raise RuntimeError(f"Launcher did not become visible with the expected title: {app.title()!r}")
        print(f"Launcher ready: {app.title()} (Tcl/Tk {app.tk.eval('info patchlevel')})")
    finally:
        app.destroy()
    return 0


def main() -> int:
    os.chdir(HERE)
    sys.path.insert(0, str(HERE))
    if sys.argv[1:] == ["--check-ui"]:
        return check_ui()
    sys.argv = [str(HERE / 'master_launcher.py'), *sys.argv[1:]]
    try:
        runpy.run_path(str(HERE / 'master_launcher.py'), run_name='__main__')
    except SystemExit as e:
        # The launcher intentionally exits when another instance is active.
        if e.code not in (0, None):
            report_failure(e)
            return 1
    except BaseException as e:
        report_failure(e)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
