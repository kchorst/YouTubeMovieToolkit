"""One validation contract for local drafts, LLM suggestions and live YouTube edits.

Reject invalid user input rather than silently cropping fields or tags.
"""
from __future__ import annotations


def parse_tags(raw: str) -> list[str]:
    """Accept the comma-separated tags presented by both graphical editors."""
    if not isinstance(raw, str):
        raise TypeError("Tags must be comma-separated text")
    return [tag.strip() for tag in raw.split(",") if tag.strip()]


def validate_metadata_fields(title: str, description: str, tags: str) -> tuple[str, str, str]:
    """Validate before writing a local CSV, accepting AI text, or contacting YouTube."""
    if not all(isinstance(value, str) for value in (title, description, tags)):
        raise TypeError("Title, description and tags must be text")
    title = title.strip()
    tags = tags.strip()
    if not 1 <= len(title) <= 100:
        raise ValueError("Title must contain 1–100 characters.")
    if len(description) > 5000:
        raise ValueError("Description must not exceed 5,000 characters.")
    parsed_tags = parse_tags(tags)
    # The API counts quotes around phrases as part of its 500-character tags budget.
    cost = sum(len(tag) + (2 if " " in tag else 0) for tag in parsed_tags) + max(0, len(parsed_tags) - 1)
    if cost > 500:
        raise ValueError(f"Tags exceed YouTube's 500-character limit ({cost} characters). Shorten tags before saving.")
    return title, description, tags
