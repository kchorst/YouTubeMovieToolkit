"""Non-destructive inclusion/exclusion decisions for movie creation."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from cot_core.file_lock import file_lock
from cot_core.image_support import IMAGE_EXTENSIONS
from cot_core.last_run_utils import write_json_atomic

MEDIA_EXTS = IMAGE_EXTENSIONS | {'.mp4', '.mov', '.m4v', '.avi', '.mkv', '.webm'}


def is_generated_movie(filename: str) -> bool:
    return bool(re.search(r'(?:_mixed(?:_\d+)?|_music|_with_audio|_no_audio|__flipbook)\.mp4$', filename, re.I))


def manifest_path(source_folder: str) -> Path:
    return Path(source_folder).resolve() / '.cot' / 'show_exclude.json'


def normalize_exclusion(path: str) -> str:
    return path.replace('\\', '/').casefold()


def report_skipped_media(skipped_media: dict, path: str, reason: str) -> None:
    """Record a per-run omission without modifying saved exclusions."""
    if path not in skipped_media:
        skipped_media[path] = reason
        print(f"  WARNING: Skipped {path}: {reason}", flush=True)


def media_files(source_folder: str) -> list[str]:
    root = Path(source_folder).resolve()
    found = []
    for current, dirs, filenames in os.walk(root):
        dirs[:] = [d for d in dirs if d.casefold() != 'exclude' and not d.startswith('.')]
        for filename in filenames:
            item = Path(current) / filename
            if item.suffix.lower() in MEDIA_EXTS and item.is_file() and not is_generated_movie(filename):
                found.append(str(item.relative_to(root)))
    return sorted(found, key=str.casefold)


def read_exclusions(source_folder: str) -> set[str]:
    manifest = manifest_path(source_folder)
    if manifest.exists():
        data = json.loads(manifest.read_text(encoding='utf-8'))
        if (not isinstance(data, dict) or data.get('version') != 1
                or not isinstance(data.get('excluded'), list)
                or any(not isinstance(item, str) for item in data['excluded'])):
            raise ValueError(f'Invalid movie exclusions file: {manifest}')
        return {normalize_exclusion(item) for item in data['excluded']}
    legacy = manifest.with_suffix('.txt')
    if not legacy.exists():
        return set()
    return {normalize_exclusion(line.strip()) for line in legacy.read_text(encoding='utf-8-sig').splitlines()
            if line.strip() and not line.lstrip().startswith('#')}


def _validated_keys(root: Path, excludes) -> set[str]:
    result = set()
    for item in excludes:
        relative = str(item).replace('\\', '/')
        candidate = (root / relative).resolve()
        if not candidate.is_relative_to(root) or candidate == root:
            raise ValueError(f'Exclusion is outside the source folder: {item}')
        result.add(normalize_exclusion(candidate.relative_to(root).as_posix()))
    return result


def set_exclusions(source_folder: str, excludes, *, expected=None) -> None:
    root = Path(source_folder).resolve()
    valid = _validated_keys(root, excludes)
    destination = manifest_path(source_folder)
    with file_lock(destination.with_suffix('.lock')):
        if expected is not None and read_exclusions(source_folder) != set(expected):
            raise ValueError('The exclusion list changed elsewhere. Reopen media review before saving.')
        write_json_atomic(str(destination), {'version': 1, 'excluded': sorted(valid)})


def add_exclusions(source_folder: str, excludes) -> None:
    root = Path(source_folder).resolve()
    additional = _validated_keys(root, excludes)
    destination = manifest_path(source_folder)
    with file_lock(destination.with_suffix('.lock')):
        combined = read_exclusions(source_folder) | additional
        write_json_atomic(str(destination), {'version': 1, 'excluded': sorted(combined)})


def exclude_one(source_folder: str, path: str) -> None:
    root = Path(source_folder).resolve()
    rel = Path(path).resolve().relative_to(root).as_posix()
    add_exclusions(source_folder, [rel])
