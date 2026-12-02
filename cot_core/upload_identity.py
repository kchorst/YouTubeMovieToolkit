"""Stable upload identity and conservative migration of legacy folder-name history.

Never infer that a modern MP4 was uploaded because a legacy trip name matched.
Unknown legacy associations require an explicit user decision in the uploader.
"""
from __future__ import annotations
import csv
from contextlib import nullcontext
import json
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from cot_core.file_lock import file_lock

_ID_LOCK = threading.RLock()
MOVIE_ID = 'movie_id'
SOURCE_FOLDER = 'source_folder'
META_MOVIES = '_movies'
LEGACY_REVIEWED = '_legacy_reviewed'


def normal_path(path):
    return os.path.normcase(os.path.realpath(os.path.expanduser(str(path)))) if path else ''


def _atomic_csv(path, fields, rows):
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix='.cot_ids_', suffix='.csv', dir=directory)
    try:
        with os.fdopen(fd, 'w', newline='', encoding='utf-8-sig') as stream:
            writer = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore')
            writer.writeheader()
            writer.writerows(rows)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def ensure_movie_ids(csv_path, *, already_locked=False):
    """Add immutable IDs to *existing* draft rows once; preserve all other CSV fields.

    Old CSVs are left untouched when no migration is required. This migration
    intentionally does not change MP4 paths, titles, or live YouTube data.
    """
    if not csv_path or not os.path.isfile(csv_path):
        return []
    lock = nullcontext() if already_locked else file_lock(normal_path(csv_path) + ".lock")
    with lock, _ID_LOCK:
        with open(csv_path, newline='', encoding='utf-8-sig') as stream:
            reader = csv.DictReader(stream)
            fields = list(reader.fieldnames or [])
            rows = list(reader)
        if not fields or len(fields) != len(set(fields)):
            raise ValueError('Metadata CSV has missing or duplicate column headers')
        if any(None in row for row in rows):
            raise ValueError('Metadata CSV has extra unlabelled values; correct the file before migration')
        changed = False
        for required in (SOURCE_FOLDER, MOVIE_ID):
            if required not in fields:
                fields.append(required)
                changed = True
        used = set()
        for row in rows:
            row.setdefault(SOURCE_FOLDER, '')
            mid = str(row.get(MOVIE_ID) or '').strip()
            if not mid or mid in used:
                mid = uuid4().hex
                row[MOVIE_ID] = mid
                changed = True
            used.add(mid)
        if changed:
            _atomic_csv(csv_path, fields, rows)
        return rows


def history_status(row, movie, history):
    """Return (status, uploaded_id) with no name-based auto-association."""
    history = history if isinstance(history, dict) else {}
    mid = str(row.get(MOVIE_ID) or '').strip()
    norm = normal_path(movie)
    movies = history.get(META_MOVIES, {})
    if not isinstance(movies, dict):
        movies = {}
    own = movies.get(mid)
    if isinstance(own, dict) and own.get('youtube_id'):
        oldpath = normal_path(own.get('movie_path'))
        if oldpath and norm and oldpath != norm:
            return ('Previously uploaded draft now points to a different MP4 — create a new draft', '')
        return ('Already uploaded — confirmed YouTube ID ' + str(own['youtube_id']), str(own['youtube_id']))
    for other_id, item in movies.items():
        if (other_id != mid and isinstance(item, dict) and item.get('youtube_id')
                and norm and normal_path(item.get('movie_path')) == norm):
            return ('Already uploaded — this exact MP4 was previously uploaded', str(item['youtube_id']))
    folder = str(row.get('folder_name') or '').strip()
    old = history.get(folder)
    reviewed = history.get(LEGACY_REVIEWED, {})
    if isinstance(old, dict) and old.get('youtube_id') and not (isinstance(reviewed, dict) and reviewed.get(mid) == folder):
        return ('Legacy upload history needs confirmation — same trip name, unknown MP4 identity', '')
    return ('', '')


def _atomic_json(path, payload):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix='.cot_upload_', suffix='.json', dir=directory)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(payload, stream, indent=2, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def mark_movie_uploaded(history, *, movie_id, movie_path, folder, youtube_id, title, uploaded_at=None):
    if not movie_id or not movie_path or not youtube_id:
        raise ValueError('A confirmed MP4 identity, path, and YouTube video ID are required')
    movies = history.setdefault(META_MOVIES, {})
    if not isinstance(movies, dict):
        raise ValueError('Invalid upload history: _movies must be a dictionary')
    existing = movies.get(movie_id)
    if isinstance(existing, dict):
        if existing.get('youtube_id') not in (None, youtube_id):
            raise ValueError('This movie ID already refers to a different YouTube video')
        if existing.get('movie_path') and normal_path(existing['movie_path']) != normal_path(movie_path):
            raise ValueError('The uploaded movie ID is already bound to another MP4 path')
    for known_id, known in movies.items():
        if known_id != movie_id and isinstance(known, dict) and known.get('youtube_id') and (
            normal_path(known.get('movie_path')) == normal_path(movie_path)):
            raise ValueError('The same MP4 was already recorded under a different movie ID')
    entry = {'movie_id': movie_id, 'movie_path': normal_path(movie_path),
             'folder_name': folder, 'youtube_id': youtube_id,
             'youtube_url': f'https://youtu.be/{youtube_id}', 'title': title,
             'uploaded_at': uploaded_at or datetime.now(timezone.utc).isoformat()}
    movies[movie_id] = entry
    history['_schema_version'] = 2
    return entry


def reconcile_legacy_history(path, *, movie_id, movie_path, folder, same_uploaded_movie):
    """Explicit user-controlled migration. Never change/delete legacy records."""
    if not movie_id or not movie_path or not folder:
        raise ValueError('Choose a specific finished movie and draft before reconciling')
    with _ID_LOCK:
        with open(path, encoding='utf-8') as f:
            history = json.load(f)
        old = history.get(folder)
        if not isinstance(old, dict) or not old.get('youtube_id'):
            raise ValueError('Legacy upload record is missing; refresh and review again')
        if same_uploaded_movie:
            mark_movie_uploaded(history, movie_id=movie_id, movie_path=movie_path,
                                folder=folder, youtube_id=str(old['youtube_id']),
                                title=str(old.get('title') or ''))
        else:
            history.setdefault(LEGACY_REVIEWED, {})[movie_id] = folder
            history['_schema_version'] = 2
        _atomic_json(path, history)
        return history
