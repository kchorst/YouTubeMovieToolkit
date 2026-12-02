"""Read local-model settings without importing the terminal-oriented metadata CLI."""
from __future__ import annotations
from dataclasses import dataclass


@dataclass(frozen=True)
class MetadataLLMSettings:
    enabled: bool
    endpoint: str
    model: str
    voice_style: str
    examples_block: str = ""


def get_metadata_llm_settings() -> MetadataLLMSettings:
    import cot_config as cfg
    cfg.load(gui_mode=True)  # Saved Settings are authoritative for a new GUI action.
    return MetadataLLMSettings(
        enabled=cfg.get("LLM_MODE", "manual_only") in ("local_llm", "lmstudio_local"),
        endpoint=(cfg.get("LOCAL_LLM_BASE_URL", "") or cfg.get("LMSTUDIO_URL", "") or "").strip(),
        model=(cfg.get("MODEL_NAME", "") or "").strip(),
        voice_style=(cfg.get("LLM_VOICE_STYLE", "") or "").strip(),
        examples_block=(cfg.get("LLM_EXAMPLES_BLOCK", "") or "").strip(),
    )


def require_metadata_llm(settings: MetadataLLMSettings) -> None:
    if not settings.enabled:
        raise RuntimeError("Local AI is disabled in Settings. Manual editing is still available.")
    if not settings.endpoint or not settings.model or settings.model.startswith("("):
        raise RuntimeError("Save a local LLM endpoint and selected model in Settings before using AI.")
