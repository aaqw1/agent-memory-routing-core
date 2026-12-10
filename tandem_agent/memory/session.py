"""Session memory: what this conversation is about (short-term)."""
from __future__ import annotations

from typing import Any


def new_session() -> dict[str, Any]:
    """Plain JSON, so any transport (web page, HTTP, CLI) can carry it."""
    return {
        "turn": 0,
        "last_intent": "",
        "last_assets": [],      # asset keys from the last answer that listed assets
        "last_room": None,      # {"name", "number", "level"}
        "last_level": None,     # level name
        "pending": None,        # an open clarification question
        "candidates": [],       # phrasings that fell through, waiting for review
    }
