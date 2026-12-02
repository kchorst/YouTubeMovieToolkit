"""Windows residual child discovery using process identity and job ownership."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile
import time

from cot_core.logging_utils import app_state_dir, log_exception

INSTALL_DIR = Path(__file__).resolve().parent.parent


def _leases_for(install_dir):
    normalized = os.path.normcase(str(Path(install_dir).resolve()))
    return app_state_dir() / "processes" / hashlib.sha256(os.fsencode(normalized)).hexdigest()


def record_owned_process(pid):
    """Record concrete Windows child and owner generations before supervising."""
    import psutil

    directory = _leases_for(INSTALL_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    child = psutil.Process(pid)
    owner = psutil.Process(os.getpid())
    data = {"pid": pid, "created": child.create_time(),
            "owner_pid": owner.pid, "owner_created": owner.create_time(),
            "image": child.name().casefold()}
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix=".lease-",
                                     dir=directory, delete=False) as receipt:
        path = Path(receipt.name)
        try:
            json.dump(data, receipt)
        except BaseException:
            receipt.close()
            path.unlink(missing_ok=True)
            raise
    final = directory / f"{pid}-{time.time_ns()}.json"
    try:
        os.replace(path, final)
    finally:
        path.unlink(missing_ok=True)
    return final


def get_command_line_windows(*, pid, log_path=None):
    try:
        import psutil

        return " ".join(psutil.Process(pid).cmdline())
    except Exception as exc:
        log_exception(context="get_command_line_windows", exc=exc, log_path=log_path)
        return ""


def _matches_scope(cmdline, scope_substrings):
    text = (cmdline or "").casefold()
    return any(part and part.strip().casefold() in text for part in scope_substrings)


def list_processes_windows(*, log_path=None):
    import psutil

    items = []
    for process in psutil.process_iter(["pid", "name", "cmdline", "create_time"]):
        info = process.info
        items.append({"image": info.get("name") or "", "pid": info["pid"],
                      "command_line": " ".join(info.get("cmdline") or ()),
                      "created": info.get("create_time")})
    return items


def find_orphans_windows(*, images, log_path=None):
    names = {name.casefold() for name in images if name}
    return [item for item in list_processes_windows(log_path=log_path)
            if item["image"].casefold() in names]


def _read_lease(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    return (int(data["pid"]), float(data["created"]), str(data["image"]),
            int(data["owner_pid"]), float(data["owner_created"]))


def _orphan_from(path, by_pid):
    import psutil

    pid, created, image, owner_pid, owner_created = _read_lease(path)
    try:
        child = psutil.Process(pid)
        if child.create_time() != created or child.name().casefold() != image:
            path.unlink(missing_ok=True)
            return None
    except psutil.NoSuchProcess:
        path.unlink(missing_ok=True)
        return None
    candidate = by_pid.get(pid)
    if candidate is None or candidate.get("created") != created or pid == os.getpid():
        return None
    try:
        if psutil.Process(owner_pid).create_time() == owner_created:
            return None
    except psutil.NoSuchProcess:
        pass
    return candidate, child


def cleanup_orphans(*, images, detect_only=True, scope_substrings=None,
                    include_commandline=True, log_path=None, confirmed_identities=None):
    """Only persisted child identities whose owner has exited are actionable."""
    scope = scope_substrings or []
    report = {"ok": True, "platform": os.name, "detect_only": detect_only,
              "found": [], "scoped": [], "unverified": [], "killed": [],
              "scope_substrings": scope}
    if os.name != "nt":
        return report
    try:
        import psutil
    except ImportError as exc:
        report["ok"] = False
        report["warning"] = "Process ownership verification requires psutil."
        log_exception(context="cleanup_orphans", exc=exc, log_path=log_path)
        return report
    try:
        found = find_orphans_windows(images=images, log_path=log_path)
    except (OSError, psutil.Error) as exc:
        report["ok"] = False
        report["warning"] = f"Process enumeration failed: {exc}"
        log_exception(context="cleanup_orphans", exc=exc, log_path=log_path)
        return report
    report["found"] = found
    by_pid = {record["pid"]: record for record in found}
    verified = []
    for directory in scope or [str(INSTALL_DIR)]:
        for path in _leases_for(directory).glob("*.json"):
            try:
                match = _orphan_from(path, by_pid)
                if match is not None:
                    verified.append((path, match))
            except (OSError, psutil.Error, ValueError, TypeError, KeyError) as exc:
                report["warning"] = "Some process ownership records could not be verified."
                log_exception(context="cleanup_orphans:lease", exc=exc, log_path=log_path)
    report["scoped"] = [candidate.copy() for _, (candidate, _) in verified]
    owned = {candidate["pid"] for candidate in report["scoped"]}
    report["unverified"] = [
        candidate.copy() for candidate in found
        if candidate["pid"] not in owned and _matches_scope(candidate["command_line"], scope)
    ]
    if not detect_only:
        for path, (candidate, proc) in verified:
            identity = (candidate["pid"], candidate["created"])
            if confirmed_identities is not None and identity not in confirmed_identities:
                continue
            try:
                # psutil checks that the original process identity still holds.
                proc.kill()
                proc.wait(timeout=2)
                path.unlink(missing_ok=True)
                report["killed"].append(candidate.copy())
            except psutil.NoSuchProcess:
                path.unlink(missing_ok=True)
            except (psutil.Error, OSError) as exc:
                report["warning"] = f"Could not close owned PID {candidate['pid']}: {exc}"
                log_exception(context="cleanup_orphans:kill", exc=exc, log_path=log_path)
    if not include_commandline:
        for key in ("found", "scoped", "unverified", "killed"):
            for candidate in report[key]:
                candidate.pop("command_line", None)
    return report
