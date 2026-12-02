"""Identity-based local upload selection. Row conflicts never block other movies."""
from __future__ import annotations
import os
from pathlib import Path
from cot_core.upload_identity import ensure_movie_ids, history_status, normal_path

VIDEO_FIELDS = ('video_file_music', 'video_file_silent', 'video_file')
PRIVACY_VALUES = ('private', 'unlisted', 'public')


def normalize_movie(path: str) -> str:
    return normal_path(path)


def upload_movie(row: dict) -> str:
    for field in VIDEO_FIELDS:
        path = str(row.get(field, '') or '').strip()
        if path and os.path.isfile(path) and Path(path).suffix.lower() == '.mp4':
            return os.path.abspath(path)
    return ''


def draft_upload_statuses(csv_path: str, upload_log: dict | None = None) -> list[dict]:
    rows = ensure_movie_ids(csv_path)
    # Multiplicity is an individually resolvable conflict; no global exception.
    counts = {}
    for row in rows:
        mp4 = upload_movie(row)
        if mp4:
            key = normalize_movie(mp4)
            counts[key] = counts.get(key, 0) + 1
    result = []
    for row in rows:
        folder = str(row.get('folder_name') or '').strip()
        title = str(row.get('title') or '').strip()
        movie = upload_movie(row)
        history_note, youtube_id = history_status(row, movie, upload_log)
        if not folder:
            status = 'Missing trip name — edit metadata'
        elif history_note:
            status = history_note
        elif not movie:
            status = 'Needs finished MP4 — choose file and save metadata'
        elif counts.get(normalize_movie(movie), 0) > 1:
            status = 'Duplicate MP4 linked to several drafts — choose another MP4 or remove the extra association'
        elif not title:
            status = 'Needs a title — review and save metadata'
        elif row.get('review_state') == 'pending':
            status = 'Needs review — open and save metadata to approve'
        else:
            status = 'Ready for upload'
        result.append({'folder':folder,'title':title,'movie':movie,'movie_id':row.get('movie_id',''),
                       'status':status,'row':row,'ready':status == 'Ready for upload',
                       'youtube_id':youtube_id})
    return result


def pending_items(csv_path: str, upload_log: dict | None = None) -> list[dict]:
    return [{'folder': item['folder'], 'movie':item['movie'],'movie_id':item['movie_id'],
             'title':item['title'],'privacy':item['row'].get('privacy','private') or 'private',
             'row':item['row']}
            for item in draft_upload_statuses(csv_path, upload_log) if item['ready']]


def validated_selection(items: list[dict], paths: list[str], visibility: str) -> list[dict]:
    if visibility not in PRIVACY_VALUES:
        raise ValueError('Select a valid YouTube visibility: Private, Unlisted, or Public.')
    if not paths:
        raise ValueError('Select at least one existing movie to upload.')
    wanted = [normalize_movie(p) for p in paths]
    if len(set(wanted)) != len(wanted):
        raise ValueError('The movie selection contains duplicates.')
    lookup = {}
    for item in items:
        key = normalize_movie(item['movie'])
        if key in lookup:
            raise ValueError('Duplicate movie in metadata CSV: ' + item['movie'])
        lookup[key] = item
    selected = []
    for key in wanted:
        if key not in lookup or not os.path.isfile(lookup[key]['movie']):
            raise ValueError('Selected movie is no longer a pending, valid upload: ' + key)
        row = lookup[key]['row'].copy()
        row['privacy'] = visibility
        selected.append(row)
    return selected


def pending_diagnostics(csv_path: str, upload_log: dict | None = None) -> dict:
    items = draft_upload_statuses(csv_path, upload_log)
    result = {'total':len(items), 'ready':0, 'already_uploaded':0, 'missing_mp4':0,
              'missing_title':0, 'needs_review':0, 'missing_folder':0, 'legacy_review':0,
              'duplicate_mp4':0, 'conflict':0,
              'csv_missing':not bool(csv_path and os.path.isfile(csv_path))}
    for item in items:
        s=item['status']
        if item['ready']: result['ready']+=1
        elif s.startswith('Already uploaded'): result['already_uploaded']+=1
        elif s.startswith('Needs finished MP4'): result['missing_mp4']+=1
        elif s.startswith('Needs review'): result['needs_review']+=1
        elif s.startswith('Needs a title'): result['missing_title']+=1
        elif s.startswith('Missing trip name'): result['missing_folder']+=1
        elif s.startswith('Legacy'): result['legacy_review']+=1
        elif s.startswith('Duplicate MP4'): result['duplicate_mp4']+=1
        else: result['conflict']+=1
    return result


def pending_diagnostics_message(info: dict) -> str:
    if info['csv_missing']:
        return 'No metadata CSV configured. Save local metadata, then Refresh Movies.'
    if not info['total']:
        return 'No saved metadata drafts. Open Local Metadata to create one.'
    messages = []
    for key, label in [('missing_mp4','need an MP4'),('missing_title','need a title'),
                       ('needs_review','need metadata review'),('already_uploaded','already uploaded'),('legacy_review','need legacy history review'),
                       ('duplicate_mp4','have duplicate MP4 links'),('conflict','need review'),
                       ('missing_folder','have no trip name')]:
        if info[key]: messages.append(f'{info[key]} draft(s) {label}')
    return '; '.join(messages) if messages else 'All saved drafts are ready for review.'
