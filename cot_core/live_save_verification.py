"""Reliable read-back verification of changed YouTube metadata (GUI-safe, pure helpers)."""
from __future__ import annotations
from cot_core.metadata_validation import parse_tags

FIELDS = ("title", "description", "tags", "privacy", "made_for_kids", "contains_synthetic_media", "license", "paid_promotion")


def normalize(field: str, value):
    """Canonical comparisons for API values; never normalize user edits on disk."""
    if field == "tags":
        # YouTube can re-order, case-normalize and deduplicate tags in read-back.
        tags = parse_tags(value) if isinstance(value, str) else value or ()
        return frozenset(str(t).strip().casefold() for t in tags if str(t).strip())
    if field in {"made_for_kids", "contains_synthetic_media", "paid_promotion"}:
        # Omitted paid-promotion disclosure is NOT the same as an explicit No.
        return None if value is None else bool(value)
    if value is None:
        return ""
    if field in {"title", "description"}:
        return str(value).replace("\r\n", "\n").replace("\r", "\n")
    return str(value)


def changed_fields(original: dict, desired: dict) -> set[str]:
    return {field for field in FIELDS if normalize(field, original.get(field)) != normalize(field, desired.get(field))}


def mismatched_fields(actual: dict, desired: dict, changed: set[str]) -> dict[str, tuple]:
    """Only fields deliberately edited by the user may fail verification."""
    return {field: (desired.get(field), actual.get(field)) for field in FIELDS
            if field in changed and normalize(field, actual.get(field)) != normalize(field, desired.get(field))}


def format_mismatches(mismatches: dict) -> str:
    return ", ".join(field.replace("_", " ") for field in mismatches) or "none"
