"""Local GUI AI draft and exact prompt preview; no terminal or YouTube writes."""
from __future__ import annotations
from cot_core.live_rewrite import build_rewrite_prompt, request_metadata_draft
from cot_core.metadata_llm_settings import MetadataLLMSettings, get_metadata_llm_settings, require_metadata_llm


def build_local_metadata_prompt(movie_name: str, title: str = "", description: str = "",
                                tags: str = "", notes: str = "", instructions: str = "",
                                *, settings: MetadataLLMSettings | None = None) -> str:
    settings = settings if settings is not None else get_metadata_llm_settings()
    base_instructions = (
        "Create a draft for this local movie. The movie name is only a clue to its destination; "
        "do not invent places visited, footage, animals or events. "
        "Use supplied factual notes for specific details."
    )
    return build_rewrite_prompt(
        title or movie_name, description, tags, notes,
        instructions=base_instructions + ("\nVideo-specific instructions: " + instructions.strip()
                                  if instructions.strip() else ""),
        voice_style=settings.voice_style,
        examples_block=settings.examples_block,
    )


def suggest_local_metadata(movie_name: str, title: str = "", description: str = "",
                           tags: str = "", notes: str = "", instructions: str = "") -> tuple[str, str, str]:
    settings = get_metadata_llm_settings()
    require_metadata_llm(settings)
    prompt = build_local_metadata_prompt(movie_name, title, description, tags, notes, instructions,
                                         settings=settings)
    return request_metadata_draft(settings, prompt)
