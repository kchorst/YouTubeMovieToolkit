"""Persistent per-user preferences and safe one-time upgrade import.

Installed application folders can be replaced without losing configuration.
Auth credentials are never placed in public release archives; they stay in
per-user storage and are copied only from a user-selected trusted installation.
"""
from __future__ import annotations
import json
import os
import shutil
import tempfile

from cot_core.file_lock import file_lock
from pathlib import Path


def settings_dir() -> Path:
    explicit = os.environ.get('COT_USER_DATA_DIR', '').strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    appdata = os.environ.get('APPDATA', '').strip()
    if appdata:
        return Path(appdata) / 'YouTubeVideoToolkit'
    return Path.home() / '.config' / 'YouTubeVideoToolkit'


def settings_file(filename: str) -> str:
    if filename not in {'cot_config.json', 'master_config.json'}:
        raise ValueError('Unexpected configuration filename')
    return str(settings_dir() / filename)


def _stage_auth(config: dict, source_dir: Path, target_dir: Path, staged_dir: Path) -> bool:
    """Prepare copies under an import-owned path without touching active credentials."""
    copied = False
    for key, filename in (('CLIENT_SECRETS', 'client_secrets.json'), ('TOKEN_FILE', 'token.json')):
        source = Path(str(config.get(key) or source_dir / filename)).expanduser()
        if not source.is_absolute():
            source = source_dir / source
        if not source.is_file():
            source = source_dir / filename
        if source.is_file():
            staged_dir.mkdir(exist_ok=True)
            dest = staged_dir / filename
            shutil.copyfile(source, dest)
            if os.name != 'nt':
                dest.chmod(0o600)
            config[key] = str(target_dir / filename)
            copied = True
    return copied


def _import_profiles(root: Path, destdir: Path, *, overwrite: bool) -> tuple[str, ...]:
    profiles = {}
    for filename in ('cot_config.json', 'master_config.json'):
        original = root / filename
        target = destdir / filename
        if original.is_file() and (overwrite or not target.exists()):
            data = json.loads(original.read_text(encoding='utf-8'))
            if not isinstance(data, dict):
                raise ValueError(f'Invalid configuration: {filename}')
            profiles[filename] = data
    if not profiles:
        return ()

    stage = Path(tempfile.mkdtemp(prefix='.profile-import-', dir=destdir))
    auth = destdir / 'auth' / stage.name.removeprefix('.')
    installed = []
    cleanup = True
    try:
        backup = stage / 'previous'
        backup.mkdir()
        config = profiles.get('cot_config.json')
        if config is not None:
            config.pop('SCRIPTS_DIR', None)
            if _stage_auth(config, root, auth, stage / 'auth'):
                auth.parent.mkdir(exist_ok=True)
                os.rename(stage / 'auth', auth)
        for filename, data in profiles.items():
            target = destdir / filename
            if target.is_file():
                shutil.copy2(target, backup / filename)
            with (stage / filename).open('w', encoding='utf-8') as stream:
                json.dump(data, stream, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
        for filename in profiles:
            os.replace(stage / filename, destdir / filename)
            installed.append(filename)
        return tuple(installed)
    except BaseException as exc:
        for filename in reversed(installed):
            saved = backup / filename
            target = destdir / filename
            try:
                if saved.is_file():
                    os.replace(saved, target)
                else:
                    target.unlink()
            except OSError as restore_error:
                cleanup = False
                exc.add_note(f'Could not restore {target}: {restore_error}. Backups remain at {backup}.')
        if cleanup and auth.is_dir():
            shutil.rmtree(auth, ignore_errors=True)
        if not cleanup and isinstance(exc, Exception):
            raise RuntimeError(f'Profile import interrupted. Recovery backups: {backup}. {exc}') from exc
        raise
    finally:
        if cleanup:
            shutil.rmtree(stage, ignore_errors=True)


def import_from_folder(previous_folder: str, overwrite: bool = False) -> tuple[str, ...]:
    """Import a previous installation's preferences and authentication safely."""
    root = Path(previous_folder).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f'Folder does not exist: {root}')
    if not (root / 'cot_config.json').is_file() and (root / 'YouTube_Video_Toolkit').is_dir():
        root = root / 'YouTube_Video_Toolkit'
    if not (root / 'cot_config.json').is_file() and not (root / 'master_config.json').is_file():
        raise ValueError('This folder does not contain toolkit configuration files.')
    destdir = settings_dir()
    destdir.mkdir(parents=True, exist_ok=True)
    with file_lock(destdir / '.profile-import.lock'):
        return _import_profiles(root, destdir, overwrite=overwrite)


def bootstrap(installation: str) -> None:
    """First launch: preserve bundled private config, otherwise use existing user settings."""
    previous = Path(installation)
    if not settings_dir().exists() or not (settings_dir() / 'cot_config.json').is_file():
        if (previous / 'cot_config.json').is_file():
            import_from_folder(str(previous), overwrite=False)
