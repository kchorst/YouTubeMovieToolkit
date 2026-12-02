"""Run a toolkit GUI and report uncaught failures, including under pythonw."""
import os
from pathlib import Path
import runpy
import sys
import traceback

from cot_core.gui_child import GUI_TOOLS, prune_diagnostics, remove_marker
from cot_core.settings_store import settings_dir


HERE = Path(__file__).resolve().parent


def _record_error(detail):
    configured = os.environ.get("COT_CHILD_ERROR_FILE")
    path = Path(configured) if configured else settings_dir() / "diagnostics" / "gui-standalone.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(detail[-16384:] + "\n", encoding="utf-8")
        prune_diagnostics(path.parent)
    except OSError:
        pass
    return path


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] not in GUI_TOOLS:
        _record_error("No valid toolkit GUI was supplied.")
        return 1
    target = HERE / "cot_gui" / args[0]
    os.chdir(HERE)
    sys.argv = [str(target), *args[1:]]
    try:
        runpy.run_path(str(target), run_name="__main__")
    except SystemExit as exc:
        if exc.code not in (0, None):
            _record_error(f"{target.name} exited with status {exc.code}.")
            return 1
    except BaseException:
        detail = traceback.format_exc()
        diagnostic = _record_error(detail)
        if sys.stderr is not None:
            print(detail, file=sys.stderr)
        if not os.environ.get("COT_CHILD_ERROR_FILE"):
            try:
                import tkinter as tk
                from tkinter import messagebox
                root = tk.Tk()
                root.withdraw()
                messagebox.showerror("Toolkit tool could not open",
                                     f"{detail.splitlines()[-1]}\n\nDetails: {diagnostic}",
                                     parent=root)
                root.destroy()
            except Exception:
                pass
        return 1
    finally:
        ready = os.environ.get("COT_CHILD_READY_FILE")
        if ready:
            remove_marker(Path(ready))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
