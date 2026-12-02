"""Explicit YouTube upload disclosures; no inferred defaults for audience or AI disclosure."""
from __future__ import annotations

LICENSES = {"youtube", "creativeCommon"}
AUDIENCE = {"made_for_kids", "not_made_for_kids"}
DISCLOSURES = {"yes", "no"}


def validate_upload_options(options: dict) -> dict:
    if not isinstance(options, dict):
        raise ValueError("Review upload audience, altered-content disclosure, and license before uploading.")
    audience = options.get("audience")
    altered = options.get("altered_content")
    license_name = options.get("license")
    paid = options.get("paid_promotion")
    if audience not in AUDIENCE:
        raise ValueError("Choose whether the video is MADE FOR KIDS (yes or no).")
    if altered not in DISCLOSURES:
        raise ValueError("Choose whether this video contains REALISTIC ALTERED OR SYNTHETIC content (yes or no).")
    if paid not in DISCLOSURES:
        raise ValueError("Choose whether your video contains PAID PROMOTION (yes or no).")
    if license_name not in LICENSES:
        raise ValueError("Choose a valid YouTube license: Standard YouTube or Creative Commons.")
    return {
        "made_for_kids": audience == "made_for_kids",
        "contains_synthetic_media": altered == "yes",
        "paid_promotion": paid == "yes",
        "license": license_name,
        "embeddable": bool(options.get("embeddable", True)),
        "public_stats": bool(options.get("public_stats", True)),
    }


def apply_upload_options(row: dict, options: dict) -> dict:
    """Return a new row; never change approved draft CSV when uploading."""
    values = validate_upload_options(options)
    result = row.copy()
    result["made_for_kids"] = "yes" if values["made_for_kids"] else "no"
    result["contains_synthetic_media"] = "yes" if values["contains_synthetic_media"] else "no"
    result["paid_promotion"] = "yes" if values["paid_promotion"] else "no"
    result["license"] = values["license"]
    result["embeddable"] = "yes" if values["embeddable"] else "no"
    result["public_stats"] = "yes" if values["public_stats"] else "no"
    return result


def yes_no(value: object, default: bool = False) -> bool:
    if value is None or str(value).strip() == "":
        return default
    return str(value).strip().casefold() in ("yes", "true", "1", "on")
