"""Single authoritative application release version and installation identity.

Read VERSION from the installation containing this module; never read a cached
version or the user's persistent settings directory.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re

INSTALL_DIR = Path(__file__).resolve().parents[1]


def read_version(root: Path = INSTALL_DIR) -> str:
    version_path = Path(root) / "VERSION"
    try:
        version = version_path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise RuntimeError(f"Missing app version file: {version_path}") from exc
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?", version):
        raise RuntimeError(f"Invalid app version in {version_path}: {version!r}")
    return version


APP_VERSION = read_version()


def running_build_info() -> str:
    return f"YouTube Video Toolkit v{APP_VERSION}\nRunning from: {INSTALL_DIR}"


def installation_instance_port(root: Path = INSTALL_DIR) -> int:
    """Avoid forwarding launches of a new install to an older open install.

    Each extracted installation has one launcher instance, but installations
    with different folders can each launch. Display paths clarify which.
    """
    canonical = os.path.normcase(str(Path(root).resolve())).casefold()
    digest = hashlib.sha256(canonical.encode("utf-8")).digest()
    return 30000 + int.from_bytes(digest[:4], "big") % 20000
