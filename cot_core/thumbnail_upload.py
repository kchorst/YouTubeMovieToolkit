"""Temporary YouTube-compatible thumbnails from supported source formats."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import tempfile

from cot_core.image_support import open_image, is_heif


@contextmanager
def youtube_thumbnail_file(source: str):
    """Use JPEG/PNG directly, otherwise convert in a throwaway directory.

    The user's HEIF/HEIC/WebP source is never renamed or modified.
    """
    if Path(source).suffix.casefold() in {'.jpg', '.jpeg', '.png'} and not is_heif(source):
        yield source
        return
    with tempfile.TemporaryDirectory(prefix='cot_youtube_thumb_') as temp:
        dest = str(Path(temp) / 'thumbnail.jpg')
        with open_image(source) as im:
            image = im.convert('RGB')
            image.thumbnail((1280, 720))
            image.save(dest, format='JPEG', quality=88, optimize=True)
        yield dest
