"""Launch toolkit GUI children with explicit readiness and bounded diagnostics."""
from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

from cot_core.settings_store import settings_dir


GUI_TOOLS = frozenset({
    "add_sound_gui.py", "analytics_gui.py", "make_show_gui.py", "media_prep_gui.py",
    "metadata_gui.py", "playlist_manager_gui.py", "upload_gui.py", "view_edit_gui.py",
})


def remove_marker(path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def pid_alive(pid):
    if sys.platform == "win32":
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))  # QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok) and code.value == 259  # STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
    except OSError:
        return False
    return True


def record_handoff(pid):
    """Tell the launcher which GUI process now carries the workflow."""
    marker = os.environ.get("COT_HANDOFF_FILE", "").strip()
    if marker:
        try:
            Path(marker).write_text(str(pid), encoding="ascii")
        except OSError:
            pass


def read_handoff(marker):
    try:
        return int(Path(marker).read_text(encoding="ascii").strip())
    except (OSError, ValueError, UnicodeError):
        return 0


def prune_diagnostics(directory):
    """Retain the newest 30 failure records in this dedicated directory."""
    try:
        paths = sorted(directory.glob("gui-*.log"), key=lambda path: path.stat().st_mtime,
                       reverse=True)
    except OSError:
        return
    for path in paths[30:]:
        remove_marker(path)


@dataclass
class GuiChild:
    process: subprocess.Popen
    ready_receipt: Path
    diagnostic: Path
    handoff: Path = None
    def is_ready(self):
        try:
            return self.ready_receipt.read_text(encoding="ascii").strip() == str(self.process.pid)
        except (OSError, UnicodeError):
            return False

    def diagnostic_tail(self):
        try:
            with self.diagnostic.open("rb") as stream:
                stream.seek(max(0, self.diagnostic.stat().st_size - 4096))
                return stream.read(4096).decode("utf-8", errors="replace").strip()
        except OSError:
            return ""

    def clear_receipt(self):
        remove_marker(self.ready_receipt)


def launch_gui_child(installation, script_name, env):
    if script_name not in GUI_TOOLS:
        raise ValueError(f"Unknown toolkit GUI: {script_name}")
    installation = Path(installation)
    target = installation / "cot_gui" / script_name
    guard = installation / "gui_startup_guard.py"
    for path in (target, guard):
        if not path.is_file():
            raise FileNotFoundError(path)
    diagnostics = settings_dir() / "diagnostics"
    diagnostics.mkdir(parents=True, exist_ok=True)
    prune_diagnostics(diagnostics)
    run_id = f"gui-{target.stem}-{os.getpid()}-{uuid.uuid4().hex}"
    ready = diagnostics / f"{run_id}.ready"
    error = diagnostics / f"{run_id}.log"
    handoff = diagnostics / f"{run_id}.handoff"
    child_env = dict(env)
    child_env.update(COT_SCRIPTS_DIR=str(installation), COT_CHILD_READY_FILE=str(ready),
                     COT_CHILD_ERROR_FILE=str(error), PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    # A workflow chain keeps the first tool's marker so the launcher can follow it.
    if not child_env.get("COT_HANDOFF_FILE"):
        child_env["COT_HANDOFF_FILE"] = str(handoff)
    handoff = Path(child_env["COT_HANDOFF_FILE"])
    flags = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if sys.platform == "win32" else {}
    proc = subprocess.Popen([sys.executable, str(guard), script_name], cwd=installation,
                            env=child_env, **flags)
    return GuiChild(proc, ready, error, handoff)


def watch_gui_child(schedule, child, *, on_ready, on_exit, timeout=60, watch_exit=True):
    """Poll on the Tk thread. Allow an unresponsive child no late handoff."""
    deadline = time.monotonic() + timeout
    ready = False

    def stop_and_reap(reason):
        proc = child.process
        if proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
        kill_at = time.monotonic() + 1.0

        def reap():
            status = proc.poll()
            if status is not None:
                child.clear_receipt()
                on_exit(status, reason)
                return
            if time.monotonic() >= kill_at:
                try:
                    proc.kill()
                except OSError:
                    pass
            schedule(100, reap)

        reap()

    def poll():
        nonlocal ready
        status = child.process.poll()
        if status is not None:
            child.clear_receipt()
            on_exit(status, "")
            return
        if not ready and child.is_ready():
            child.clear_receipt()
            ready = True
            try:
                on_ready()
            except Exception as exc:
                stop_and_reap(f"The next window opened but the handoff failed: {exc}")
                return
            if not watch_exit:
                return
        if not ready and time.monotonic() >= deadline:
            stop_and_reap("The tool did not signal that its window had opened.")
            return
        schedule(200, poll)

    schedule(100, poll)
