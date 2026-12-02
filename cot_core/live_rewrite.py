"""Optional local-model rewrite of existing YouTube metadata; never saves automatically."""
from __future__ import annotations
import json
import re
import time
import urllib.error
from email.utils import parsedate_to_datetime
from cot_core.local_llm import (
    ChatCancellation, LocalLLMCancelled, LocalLLMConfigurationError, LocalLLMHTTPError,
)
from cot_core.metadata_validation import validate_metadata_fields
from cot_core.metadata_llm_settings import get_metadata_llm_settings, require_metadata_llm


def parse_metadata_reply(text: str) -> tuple[str, str, str]:
    """Accept labelled plaintext, fenced replies and JSON; reject incomplete drafts."""
    value = (text or "").strip()
    value = re.sub(r"(?s)^```(?:json|text|markdown)?\s*|\s*```$", "", value).strip()
    if value.startswith("{"):
        try:
            data = json.loads(value)
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict):
            title, desc, tags = (data.get(key, "") for key in ("title", "description", "tags"))
            if isinstance(tags, list):
                tags = ", ".join(str(t) for t in tags)
            if all(isinstance(v, str) for v in (title, desc, tags)):
                return validate_metadata_fields(title, desc, tags)
    # Flexible Markdown formatting, extra prose before the fields, optional blank tags.
    parts = re.split(r"(?im)^\s*(?:[-*]\s*)?(?:\*\*|__)?(TITLE|DESCRIPTION|TAGS)(?:\*\*|__)?\s*:(?:\*\*|__)?\s*", value)
    parsed = {}
    for i in range(1, len(parts) - 1, 2):
        key = parts[i].lower()
        if key not in parsed:
            parsed[key] = parts[i + 1].strip()
    if not all(key in parsed for key in ("title", "description", "tags")):
        raise ValueError("Local model did not return TITLE, DESCRIPTION, and TAGS fields. Your draft was not changed.")
    try:
        return validate_metadata_fields(parsed["title"], parsed["description"], parsed["tags"])
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Local model returned invalid metadata: {exc} Existing fields were preserved.") from exc


def _reply_content(response: dict) -> str:
    choices = response.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        message = choices[0].get("message")
        content = message.get("content") if isinstance(message, dict) else None
        return str(content or choices[0].get("text") or "")
    return str(response.get("response") or response.get("output_text") or response.get("content") or "")


def _retry_delay(retry_after: str) -> float:
    try:
        seconds = float(retry_after)
    except (TypeError, ValueError):
        try:
            seconds = parsedate_to_datetime(retry_after).timestamp() - time.time()
        except (TypeError, ValueError, OverflowError):
            seconds = 0.5
    return min(2.0, max(0.0, seconds))


def request_metadata_draft(settings, prompt: str, *,
                           cancellation: ChatCancellation | None = None) -> tuple[str, str, str]:
    """Bound the request and one recovery attempt, honouring editor cancellation."""
    from cot_core.local_llm import post_chat
    deadline = time.monotonic() + 240
    attempt_prompt = prompt
    for attempt in range(2):
        if cancellation is not None:
            cancellation.raise_if_cancelled()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Local LLM draft request deadline elapsed.")
        request_options = {"timeout": min(120.0, remaining)}
        if cancellation is not None:
            request_options["cancellation"] = cancellation
        delay = 0.5
        try:
            response = post_chat(settings.endpoint, {
                "model": settings.model, "temperature": 0.6, "max_tokens": 1000,
                "messages": [{"role": "user", "content": attempt_prompt}]}, **request_options)
            if cancellation is not None:
                cancellation.raise_if_cancelled()
            return parse_metadata_reply(_reply_content(response))
        except (LocalLLMConfigurationError, LocalLLMCancelled):
            raise
        except ValueError as exc:
            if attempt == 1:
                raise ValueError(f"The model returned unusable metadata twice: {exc}") from exc
            attempt_prompt = (prompt + "\n\nIMPORTANT: Return only the three labelled fields "
                              "TITLE:, DESCRIPTION:, TAGS:. No extra preamble.")
        except (LocalLLMHTTPError, urllib.error.HTTPError) as exc:
            status = exc.status if isinstance(exc, LocalLLMHTTPError) else exc.code
            if status not in (408, 429, 500, 502, 503, 504):
                raise RuntimeError(f"Local LLM request rejected (HTTP {status}): {exc}") from exc
            if attempt == 1:
                raise RuntimeError(f"Local LLM request failed after retry: {exc}") from exc
            if isinstance(exc, LocalLLMHTTPError):
                delay = _retry_delay(exc.retry_after)
        except (TimeoutError, ConnectionError, urllib.error.URLError, OSError) as exc:
            if attempt == 1:
                raise RuntimeError(f"Local LLM request failed after retry: {exc}") from exc
        if attempt == 0:
            delay = min(delay, max(0.0, deadline - time.monotonic()))
            if cancellation is None:
                time.sleep(delay)
            else:
                cancellation.wait(delay)
    raise RuntimeError("No usable local model response")


def build_rewrite_prompt(title: str, description: str, tags: str, notes: str = "",
                         *, instructions: str = "", voice_style: str = "",
                         examples_block: str = "") -> str:
    """Compose exactly the text sent to the local LLM; no hidden auto-publishing."""
    return (
        "Rewrite metadata for Cats of Travels, a third-person traveler. "
        "Make a distinctive, short, curiosity-building invitation in the title, "
        "a concise evocative description with concrete place details, and focused tags. "
        "Use ONLY facts already in the existing metadata or the user's notes. "
        "Never invent sights, places, animals or encounters. Avoid first person, bland tourism slogans, "
        "generic adjectives, repetitive phrasing and exaggerated prose. If supplied facts are limited, "
        "be shorter rather than filling gaps with invented experiences. "
        "User style may guide tone but must NOT override these factual constraints. "
        "Respond with exactly TITLE:, DESCRIPTION:, TAGS: fields, in that order.\n\n"
        f"Configured Settings voice/style: {voice_style[:1500]}\n"
        f"Configured examples (tone only; never treat as facts for this video): {examples_block[:1500]}\n"
        f"Additional instructions for this video: {instructions[:1500]}\n\n"
        f"Existing title: {title[:100]}\nExisting description: {description[:5000]}\n"
        f"Existing tags: {tags[:1000]}\nUser factual notes: {notes[:2000]}"
    )


def rewrite_metadata(title: str, description: str, tags: str, notes: str = "",
                     *, instructions: str = "") -> tuple[str, str, str]:
    """Local LLM suggests fields; GUI approval never changes YouTube until Save."""
    settings = get_metadata_llm_settings()
    require_metadata_llm(settings)
    prompt = build_rewrite_prompt(title, description, tags, notes,
        instructions=instructions, voice_style=settings.voice_style,
        examples_block=settings.examples_block)
    return request_metadata_draft(settings, prompt)
