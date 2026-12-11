"""Session memory: what this conversation is about (short-term)."""
from __future__ import annotations

from typing import Any


def new_session() -> dict[str, Any]:
    """The keys every conversation has. A domain adds what it remembers (``Domain.new_session``).

    Plain JSON, so any transport (web page, HTTP, CLI) can carry it.
    """
    return {
        "turn": 0,
        "last_intent": "",
        "pending": None,        # an open clarifying question, with the question it interrupted
    }
