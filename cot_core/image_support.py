"""Shared still-image discovery and optional HEIF/HEIC Pillow decoding.

Use the original image files directly. No conversion or relocation of source
media takes place; Pillow decodes each frame in memory during rendering.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from PIL import Image

IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"})
HEIF_EXTENSIONS = frozenset({".heic", ".heif"})
_HEIF_REGISTERED = False


def is_heif(path: str | Path) -> bool:
    """Detect HEIF by declared extension or ISO-BMFF file signature.

    Renaming a HEIF photo to final.jpg does not convert it; sniff the header so
    we can register the correct decoder instead of treating the image as JPEG.
    """
    if Path(path).suffix.lower() in HEIF_EXTENSIONS:
        return True
    if Path(path).suffix.lower() not in IMAGE_EXTENSIONS:
        return False
    try:
        with open(path, 'rb') as stream:
            header = stream.read(16)
        return (len(header) >= 12 and header[4:8] == b'ftyp' and
                header[8:12] in {b'heic', b'heix', b'hevc', b'hevx', b'mif1', b'mif2', b'miaf', b'msf1', b'avif'})
    except OSError:
        return False


def ensure_decoder(path: str | Path) -> None:
    """Install HEIF Pillow opener on demand, with actionable dependency error."""
    global _HEIF_REGISTERED
    if not is_heif(path) or _HEIF_REGISTERED:
        return
    try:
        from pillow_heif import register_heif_opener
    except ImportError as exc:
        raise RuntimeError(
            "HEIF/HEIC photos were selected, but their decoder is not installed. "
            "Close the toolkit and run: python -m pip install -r requirements.txt "
            "(using the same Python as launch.bat). Original photos are untouched."
        ) from exc
    try:
        register_heif_opener(thumbnails=False)
    except Exception as exc:
        raise RuntimeError(f"Could not initialize the HEIF/HEIC decoder: {exc}") from exc
    _HEIF_REGISTERED = True


def open_image(path: str | Path):
    """Pillow Image.open, with HEIF plugin registration for selected files."""
    ensure_decoder(path)
    return Image.open(path)


def exif_capture_timestamp(path: str | Path) -> Optional[float]:
    """Read original photo capture time, including EXIF sub-IFDs used by phones.

    For JPEG/HEIF, DateTimeOriginal normally lives in the EXIF IFD, not
    necessarily at the root of Pillow's Exif mapping. This is important when
    camera filenames are generic and chronological ordering depends on EXIF.
    """
    with open_image(path) as image:
        exif = image.getexif()
        sources = []
        try:
            nested = exif.get_ifd(0x8769)  # EXIF IFD pointer (34665)
            if nested:
                sources.append(nested)
        except (AttributeError, KeyError, TypeError, ValueError):
            pass
        sources.append(exif)
        for source in sources:
            # Prefer original capture over digitized or last-modified date.
            for tag in (36867, 36868, 306):
                value = source.get(tag)
                if isinstance(value, bytes):
                    value = value.decode("ascii", errors="replace")
                if not value:
                    continue
                try:
                    stamp = str(value).strip("\x00 ")
                    parsed = datetime.strptime(stamp[:19], "%Y:%m:%d %H:%M:%S")
                    offset_tag = {36867: 36881, 36868: 36882, 306: 36880}[tag]
                    offset = source.get(offset_tag) or stamp[19:].strip()
                    if isinstance(offset, bytes):
                        offset = offset.decode("ascii", errors="replace")
                    if offset:
                        try:
                            parsed = parsed.replace(tzinfo=datetime.strptime(str(offset).strip("\x00 "), "%z").tzinfo)
                        except ValueError:
                            pass
                    return parsed.timestamp()
                except (TypeError, ValueError):
                    pass
    return None
